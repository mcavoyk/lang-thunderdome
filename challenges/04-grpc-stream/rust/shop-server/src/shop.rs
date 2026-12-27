//! The Shop service: checks messages, calls `shop_core` and builds replies.

use std::collections::HashMap;
use std::pin::Pin;

use shop_core::{Error, FNV0, MAX_CENTS, Stock, check_user, fnv, mix, next_price, require};
use shop_proto::shop_server::Shop;
use shop_proto::{
    Address, Cart, Catalog, Category, Dimensions, Event, EventKind, EventSummary, GetUserRequest,
    Money, Order, OrderStatus, Payment, PlaceOrderRequest, PriceTick, Product, Quote,
    RepriceCatalogRequest, SearchProductsRequest, SearchProductsResponse, StockLevel, StockUpdate,
    User, WatchPricesRequest, discount, payment,
};
use tokio_stream::{Stream, StreamExt};
use tonic::{Request, Response, Status, Streaming};

const MAX_CATEGORY_DEPTH: u32 = 8;

const FIRST: [&str; 8] = [
    "Ada", "Bo", "Chidi", "Dana", "Elif", "Femi", "Grace", "Hiro",
];
const LAST: [&str; 8] = [
    "Ito", "Jones", "Khan", "Lopez", "Moreau", "Novak", "Okafor", "Park",
];
const CITY: [&str; 8] = [
    "Austin", "Boston", "Chicago", "Denver", "Fresno", "New York", "Portland", "Seattle",
];
const REGION: [&str; 8] = ["TX", "MA", "IL", "CO", "CA", "NY", "OR", "WA"];
const ADJECTIVE: [&str; 8] = [
    "Bright", "Compact", "Durable", "Folding", "Heavy", "Light", "Quiet", "Smart",
];
const NOUN: [&str; 8] = [
    "Backpack", "Camera", "Desk", "Fan", "Kettle", "Lamp", "Mixer", "Speaker",
];
const COLOR: [&str; 8] = [
    "amber", "black", "blue", "green", "grey", "red", "teal", "white",
];

fn status(error: Error) -> Status {
    match error {
        Error::Invalid => Status::invalid_argument("invalid argument"),
        Error::NotFound => Status::not_found("not found"),
        Error::Precondition => Status::failed_precondition("failed precondition"),
    }
}

/// Picks a word using the low 3 bits of `bits`.
fn pick(words: &[&'static str; 8], bits: u64) -> &'static str {
    words[(bits % 8) as usize]
}

fn usd(cents: i64) -> Option<Money> {
    Some(Money {
        cents,
        currency: "USD".to_owned(),
    })
}

/// Checks everything about a `Money` except its amount, which `shop_core` checks.
fn price(money: Option<&Money>) -> Result<i64, Error> {
    money
        .filter(|m| m.currency == "USD")
        .map(|m| m.cents)
        .ok_or(Error::Invalid)
}

fn user(req: &GetUserRequest) -> Result<User, Error> {
    check_user(req.user_id)?;
    let h = mix(req.user_id);
    let (first, last) = (pick(&FIRST, h), pick(&LAST, h >> 8));
    let mut roles = vec!["buyer".to_owned()];
    if (h >> 24) & 1 == 1 {
        roles.push("reviewer".to_owned());
    }
    if (h >> 25) & 1 == 1 {
        roles.push("seller".to_owned());
    }
    let mut email = format!("{first}.{last}.{}@example.com", req.user_id);
    email.make_ascii_lowercase();
    Ok(User {
        user_id: req.user_id,
        name: format!("{first} {last}"),
        email,
        tier: 1 + ((h >> 16) % 3) as i32,
        roles,
        created_ms: 1_600_000_000_000 + (h % 100_000_000_000) as i64,
        address: req.include_address.then(|| Address {
            line1: format!("{} Main St", 1 + (h >> 32) % 999),
            city: pick(&CITY, h >> 40).to_owned(),
            region: pick(&REGION, h >> 40).to_owned(),
            postal_code: format!("{:05}", (h >> 44) % 100_000),
            country: "US".to_owned(),
        }),
    })
}

fn product(p: u64, category: &str) -> Product {
    let mut attributes = HashMap::from([("color".to_owned(), pick(&COLOR, p >> 48).to_owned())]);
    if !category.is_empty() {
        attributes.insert("category".to_owned(), category.to_owned());
    }
    Product {
        sku: format!("SKU-{:08X}", p as u32),
        title: format!("{} {}", pick(&ADJECTIVE, p >> 32), pick(&NOUN, p >> 40)),
        price: usd(100 + ((p >> 8) % 100_000) as i64),
        dimensions: Some(Dimensions {
            width_mm: 10 + ((p >> 4) % 990) as u32,
            height_mm: 10 + ((p >> 14) % 990) as u32,
            depth_mm: 10 + ((p >> 24) % 990) as u32,
            weight_kg: ((p >> 34) % 10_000) as f64 / 8.0,
        }),
        attributes,
    }
}

fn search(req: &SearchProductsRequest) -> Result<SearchProductsResponse, Error> {
    require((1..=100).contains(&req.query.len()) && (1..=100).contains(&req.page_size))?;
    let q = fnv(FNV0, req.query.as_bytes());
    let total = 20 + q % 180;
    let start = u64::from(req.page) * u64::from(req.page_size);
    let end = start + u64::from(req.page_size);
    Ok(SearchProductsResponse {
        products: (start..end.min(total))
            .map(|i| product(mix(q.wrapping_add(i)), &req.category))
            .filter(|p| match (&p.price, req.max_cents) {
                (Some(price), Some(max)) => price.cents <= max,
                _ => true,
            })
            .collect(),
        total: total as u32,
        next_page: if end < total { req.page + 1 } else { 0 },
    })
}

fn quote(cart: &Cart) -> Result<Quote, Error> {
    require((1..=1000).contains(&cart.lines.len()) && cart.discounts.len() <= 10)?;
    let mut sum = shop_core::Cart::default();
    for line in &cart.lines {
        sum.add_line(line.quantity, price(line.unit_price.as_ref())?)?;
    }
    for discount in &cart.discounts {
        match &discount.kind {
            Some(discount::Kind::PercentBps(bps)) => sum.percent_off(*bps)?,
            Some(discount::Kind::AmountOff(money)) => sum.amount_off(price(Some(money))?)?,
            None => return Err(Error::Invalid),
        }
    }
    let totals = sum.totals(cart.ship_to.as_ref().map_or("", |a| &a.region));
    Ok(Quote {
        subtotal: usd(totals.subtotal),
        discount: usd(totals.discount),
        tax: usd(totals.tax),
        total: usd(totals.total),
    })
}

fn payment_label(payment: Option<&Payment>) -> Result<String, Error> {
    match payment.and_then(|p| p.method.as_ref()) {
        Some(payment::Method::CardLast4(digits))
            if digits.len() == 4 && digits.bytes().all(|b| b.is_ascii_digit()) =>
        {
            Ok(format!("card ****{digits}"))
        }
        Some(payment::Method::WalletToken(token)) if !token.is_empty() => Ok("wallet".to_owned()),
        _ => Err(Error::Invalid),
    }
}

fn order(req: &PlaceOrderRequest) -> Result<Order, Error> {
    let quote = quote(req.cart.as_ref().ok_or(Error::Invalid)?)?;
    let payment_label = payment_label(req.payment.as_ref())?;
    let key: [u8; 16] = req
        .idempotency_key
        .as_slice()
        .try_into()
        .map_err(|_| Error::Invalid)?;
    check_user(req.user_id)?;
    let total = price(quote.total.as_ref())?;
    if total > MAX_CENTS {
        return Err(Error::Precondition);
    }
    let key = u128::from_le_bytes(key);
    let halves = key as u64 ^ (key >> 64) as u64;
    Ok(Order {
        order_id: mix(req.user_id ^ total as u64 ^ halves),
        user_id: req.user_id,
        status: OrderStatus::Placed.into(),
        quote: Some(quote),
        payment_label,
    })
}

/// Updates prices in place and returns the number of products and their new total.
fn reprice(categories: &mut [Category], change_bps: i32, depth: u32) -> Result<(u32, i64), Error> {
    require(categories.is_empty() || depth <= MAX_CATEGORY_DEPTH)?;
    let (mut count, mut total) = (0, 0);
    for category in categories {
        for item in &mut category.products {
            let money = item
                .price
                .as_mut()
                .filter(|m| m.currency == "USD")
                .ok_or(Error::Invalid)?;
            money.cents = shop_core::reprice(money.cents, change_bps)?;
            count += 1;
            total += money.cents;
        }
        let (c, t) = reprice(&mut category.children, change_bps, depth + 1)?;
        count += c;
        total += t;
    }
    Ok((count, total))
}

fn repriced_catalog(req: RepriceCatalogRequest) -> Result<Catalog, Error> {
    require((-10_000..=10_000).contains(&req.change_bps))?;
    let mut catalog = req.catalog.ok_or(Error::Invalid)?;
    let (count, total) = reprice(&mut catalog.categories, req.change_bps, 1)?;
    catalog.revision = catalog.revision.wrapping_add(1);
    catalog.product_count = count;
    catalog.total = usd(total);
    Ok(catalog)
}

fn price_ticks(req: WatchPricesRequest) -> Result<impl Iterator<Item = PriceTick>, Error> {
    require(
        !req.sku.is_empty()
            && (1..=MAX_CENTS).contains(&req.start_cents)
            && (1..=100_000).contains(&req.count),
    )?;
    let mut price = req.start_cents;
    Ok((0..req.count).map(move |i| {
        let next = next_price(price, req.seed, u64::from(i));
        let change_cents = (next - price) as i32;
        price = next;
        PriceTick {
            sequence: i,
            price: usd(next),
            change_cents,
        }
    }))
}

fn add_event(summary: &mut EventSummary, event: &Event) -> Result<(), Error> {
    require(event.sequence == summary.count)?;
    let kind = match EventKind::try_from(event.kind) {
        Ok(EventKind::View) => 0,
        Ok(EventKind::Click) => 1,
        Ok(EventKind::Purchase) => 2,
        _ => return Err(Error::Invalid),
    };
    summary.count += 1;
    summary.payload_bytes += event.payload.len() as u64;
    summary.checksum = fnv(summary.checksum, &event.payload);
    summary.value_sum += event.value;
    summary.kind_counts[kind] += 1;
    Ok(())
}

fn stock_level(stock: &mut Stock, update: StockUpdate) -> Result<StockLevel, Error> {
    require(!update.sku.is_empty())?;
    let level = stock.apply(update.sequence, update.warehouse, update.delta)?;
    Ok(StockLevel {
        sequence: update.sequence,
        sku: update.sku,
        on_hand: level.on_hand,
        low: level.low,
        checksum: level.checksum,
    })
}

type ReplyStream<T> = Pin<Box<dyn Stream<Item = Result<T, Status>> + Send>>;

pub struct Service;

#[tonic::async_trait]
impl Shop for Service {
    type WatchPricesStream = ReplyStream<PriceTick>;
    type SyncStockStream = ReplyStream<StockLevel>;

    async fn get_user(&self, req: Request<GetUserRequest>) -> Result<Response<User>, Status> {
        user(req.get_ref()).map(Response::new).map_err(status)
    }

    async fn search_products(
        &self,
        req: Request<SearchProductsRequest>,
    ) -> Result<Response<SearchProductsResponse>, Status> {
        search(req.get_ref()).map(Response::new).map_err(status)
    }

    async fn quote_cart(&self, req: Request<Cart>) -> Result<Response<Quote>, Status> {
        quote(req.get_ref()).map(Response::new).map_err(status)
    }

    async fn place_order(
        &self,
        req: Request<PlaceOrderRequest>,
    ) -> Result<Response<Order>, Status> {
        order(req.get_ref()).map(Response::new).map_err(status)
    }

    async fn reprice_catalog(
        &self,
        req: Request<RepriceCatalogRequest>,
    ) -> Result<Response<Catalog>, Status> {
        repriced_catalog(req.into_inner())
            .map(Response::new)
            .map_err(status)
    }

    async fn watch_prices(
        &self,
        req: Request<WatchPricesRequest>,
    ) -> Result<Response<Self::WatchPricesStream>, Status> {
        let ticks = price_ticks(req.into_inner()).map_err(status)?;
        Ok(Response::new(Box::pin(tokio_stream::iter(ticks.map(Ok)))))
    }

    async fn record_events(
        &self,
        req: Request<Streaming<Event>>,
    ) -> Result<Response<EventSummary>, Status> {
        let mut events = req.into_inner();
        let mut summary = EventSummary {
            checksum: FNV0,
            kind_counts: vec![0; 3],
            ..Default::default()
        };
        while let Some(event) = events.message().await? {
            add_event(&mut summary, &event).map_err(status)?;
        }
        Ok(Response::new(summary))
    }

    async fn sync_stock(
        &self,
        req: Request<Streaming<StockUpdate>>,
    ) -> Result<Response<Self::SyncStockStream>, Status> {
        let mut stock = Stock::default();
        // The next update is only read when the transport asks for another reply, so a full
        // receive window on the client also stops the reads.
        let levels = req
            .into_inner()
            .map(move |update| stock_level(&mut stock, update?).map_err(status));
        Ok(Response::new(Box::pin(levels)))
    }
}
