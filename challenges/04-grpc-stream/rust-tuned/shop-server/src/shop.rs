//! The Shop service: checks messages, calls `shop_core` and builds replies.

use std::collections::HashMap;

use buffa::{MessageField, RepeatedView};
use connectrpc::interceptor::{StreamRequest, StreamResponse, UnaryRequest, UnaryResponse};
use connectrpc::{
    ConnectError, Encodable, ErrorCode, InboundStream, Interceptor, Next, NextStream,
    PayloadStream, PreEncoded, RequestContext, Response, ServiceRequest, ServiceResult,
    ServiceStream,
};
use futures::{StreamExt, stream};
use shop_core::{Error, FNV0, MAX_CENTS, Stock, check_user, fnv, mix, next_price, require};
use shop_proto::__buffa::view::oneof::{discount, payment};
use shop_proto::connect::Shop;
use shop_proto::*;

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

fn status(error: Error) -> ConnectError {
    match error {
        Error::Invalid => ConnectError::new(ErrorCode::InvalidArgument, "invalid argument"),
        Error::NotFound => ConnectError::new(ErrorCode::NotFound, "not found"),
        Error::Precondition => {
            ConnectError::new(ErrorCode::FailedPrecondition, "failed precondition")
        }
    }
}

/// The spec wants `INTERNAL` for a message that is not valid protobuf; connectrpc uses
/// `INVALID_ARGUMENT`.
fn malformed(mut error: ConnectError) -> ConnectError {
    if std::iter::successors(std::error::Error::source(&error), |e| e.source())
        .any(|e| e.is::<buffa::DecodeError>())
    {
        error.code = ErrorCode::Internal;
    }
    error
}

/// Applies `malformed` to calls that fail before or in their handler.
pub struct Malformed;

#[connectrpc::async_trait]
impl Interceptor for Malformed {
    async fn intercept_unary(
        &self,
        req: UnaryRequest,
        next: Next<'_>,
    ) -> Result<UnaryResponse, ConnectError> {
        next.run(req).await.map_err(malformed)
    }
    async fn intercept_streaming(
        &self,
        req: StreamRequest,
        inbound: PayloadStream,
        next: NextStream<'_>,
    ) -> Result<StreamResponse, ConnectError> {
        next.run(req, inbound).await.map_err(malformed)
    }
}

/// Picks a word using the low 3 bits of `bits`.
fn pick(words: &[&'static str; 8], bits: u64) -> &'static str {
    words[(bits % 8) as usize]
}

fn usd(cents: i64) -> MessageField<Money, buffa::Inline<Money>> {
    MessageField::some(Money {
        cents,
        currency: "USD".to_owned(),
        ..Default::default()
    })
}

/// Checks everything about a `Money` except its amount, which `shop_core` checks.
fn price(money: Option<&MoneyView>) -> Result<i64, Error> {
    money
        .filter(|m| m.currency == "USD")
        .map(|m| m.cents)
        .ok_or(Error::Invalid)
}

fn user(req: &GetUserRequestView) -> Result<User, Error> {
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
        tier: (1 + ((h >> 16) % 3) as i32).into(),
        roles,
        created_ms: 1_600_000_000_000 + (h % 100_000_000_000) as i64,
        address: req
            .include_address
            .then(|| Address {
                line1: format!("{} Main St", 1 + (h >> 32) % 999),
                city: pick(&CITY, h >> 40).to_owned(),
                region: pick(&REGION, h >> 40).to_owned(),
                postal_code: format!("{:05}", (h >> 44) % 100_000),
                country: "US".to_owned(),
                ..Default::default()
            })
            .into(),
        ..Default::default()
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
        dimensions: MessageField::some(Dimensions {
            width_mm: 10 + ((p >> 4) % 990) as u32,
            height_mm: 10 + ((p >> 14) % 990) as u32,
            depth_mm: 10 + ((p >> 24) % 990) as u32,
            weight_kg: ((p >> 34) % 10_000) as f64 / 8.0,
            ..Default::default()
        }),
        attributes: attributes.into_iter().collect(),
        ..Default::default()
    }
}

fn search(req: &SearchProductsRequestView) -> Result<SearchProductsResponse, Error> {
    require((1..=100).contains(&req.query.len()) && (1..=100).contains(&req.page_size))?;
    let q = fnv(FNV0, req.query.as_bytes());
    let total = 20 + q % 180;
    let start = u64::from(req.page) * u64::from(req.page_size);
    let end = start + u64::from(req.page_size);
    Ok(SearchProductsResponse {
        products: (start..end.min(total))
            .map(|i| product(mix(q.wrapping_add(i)), req.category))
            .filter(|p| match (p.price.as_option(), req.max_cents) {
                (Some(price), Some(max)) => price.cents <= max,
                _ => true,
            })
            .collect(),
        total: total as u32,
        next_page: if end < total { req.page + 1 } else { 0 },
        ..Default::default()
    })
}

fn quote(cart: &CartView) -> Result<Quote, Error> {
    require((1..=1000).contains(&cart.lines.len()) && cart.discounts.len() <= 10)?;
    let mut sum = shop_core::Cart::default();
    for line in &cart.lines {
        sum.add_line(line.quantity, price(line.unit_price.as_option())?)?;
    }
    for discount in &cart.discounts {
        match &discount.kind {
            Some(discount::Kind::PercentBps(bps)) => sum.percent_off(*bps)?,
            Some(discount::Kind::AmountOff(money)) => sum.amount_off(price(Some(money))?)?,
            None => return Err(Error::Invalid),
        }
    }
    let totals = sum.totals(cart.ship_to.as_option().map_or("", |a| a.region));
    Ok(Quote {
        subtotal: usd(totals.subtotal),
        discount: usd(totals.discount),
        tax: usd(totals.tax),
        total: usd(totals.total),
        ..Default::default()
    })
}

fn payment_label(payment: Option<&PaymentView>) -> Result<String, Error> {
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

fn order(req: &PlaceOrderRequestView) -> Result<Order, Error> {
    let quote = quote(req.cart.as_option().ok_or(Error::Invalid)?)?;
    let payment_label = payment_label(req.payment.as_option())?;
    let key: [u8; 16] = req.idempotency_key.try_into().map_err(|_| Error::Invalid)?;
    check_user(req.user_id)?;
    let total = quote.total.cents;
    if total > MAX_CENTS {
        return Err(Error::Precondition);
    }
    let key = u128::from_le_bytes(key);
    let halves = key as u64 ^ (key >> 64) as u64;
    Ok(Order {
        order_id: mix(req.user_id ^ total as u64 ^ halves),
        user_id: req.user_id,
        status: OrderStatus::ORDER_STATUS_PLACED.into(),
        quote: MessageField::some(quote),
        payment_label,
        ..Default::default()
    })
}

/// Updates prices in place and returns the number of products and their new total. The catalog's
/// strings stay borrowed from the request.
fn reprice(
    categories: &mut RepeatedView<CategoryView>,
    change_bps: i32,
    depth: u32,
) -> Result<(u32, i64), Error> {
    require(categories.is_empty() || depth <= MAX_CATEGORY_DEPTH)?;
    let (mut count, mut total) = (0, 0);
    for category in categories.as_mut_vec() {
        for item in category.products.as_mut_vec() {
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

fn repriced_catalog(req: &RepriceCatalogRequestView) -> Result<PreEncoded<Catalog>, Error> {
    require((-10_000..=10_000).contains(&req.change_bps))?;
    let mut catalog = req.catalog.as_option().ok_or(Error::Invalid)?.clone();
    let (count, total) = reprice(&mut catalog.categories, req.change_bps, 1)?;
    catalog.revision = catalog.revision.wrapping_add(1);
    catalog.product_count = count;
    catalog.total = MoneyView {
        cents: total,
        currency: "USD",
        ..Default::default()
    }
    .into();
    Ok(PreEncoded::from_view(&catalog))
}

fn price_ticks(
    req: &WatchPricesRequestView,
) -> Result<impl Iterator<Item = PriceTick> + use<>, Error> {
    require(
        !req.sku.is_empty()
            && (1..=MAX_CENTS).contains(&req.start_cents)
            && (1..=100_000).contains(&req.count),
    )?;
    let mut price = req.start_cents;
    let seed = req.seed;
    Ok((0..req.count).map(move |i| {
        let next = next_price(price, seed, u64::from(i));
        let change_cents = (next - price) as i32;
        price = next;
        PriceTick {
            sequence: i,
            price: usd(next),
            change_cents,
            ..Default::default()
        }
    }))
}

fn add_event(summary: &mut EventSummary, event: &EventView) -> Result<(), Error> {
    require(event.sequence == summary.count)?;
    let kind = match event.kind.as_known() {
        Some(EventKind::EVENT_KIND_VIEW) => 0,
        Some(EventKind::EVENT_KIND_CLICK) => 1,
        Some(EventKind::EVENT_KIND_PURCHASE) => 2,
        _ => return Err(Error::Invalid),
    };
    summary.count += 1;
    summary.payload_bytes += event.payload.len() as u64;
    summary.checksum = fnv(summary.checksum, event.payload);
    summary.value_sum += event.value;
    summary.kind_counts[kind] += 1;
    Ok(())
}

fn stock_level(stock: &mut Stock, update: &StockUpdateView) -> Result<StockLevel, Error> {
    require(!update.sku.is_empty())?;
    let level = stock.apply(update.sequence, update.warehouse, update.delta)?;
    Ok(StockLevel {
        sequence: update.sequence,
        sku: update.sku.to_owned(),
        on_hand: level.on_hand,
        low: level.low,
        checksum: level.checksum,
        ..Default::default()
    })
}

pub struct Service;

// `use<>` says that replies borrow nothing from the request.
#[allow(refining_impl_trait)]
impl Shop for Service {
    async fn get_user(
        &self,
        _: RequestContext,
        req: ServiceRequest<'_, GetUserRequest>,
    ) -> ServiceResult<impl Encodable<User> + use<>> {
        user(&req).map(Response::new).map_err(status)
    }
    async fn search_products(
        &self,
        _: RequestContext,
        req: ServiceRequest<'_, SearchProductsRequest>,
    ) -> ServiceResult<impl Encodable<SearchProductsResponse> + use<>> {
        search(&req).map(Response::new).map_err(status)
    }
    async fn quote_cart(
        &self,
        _: RequestContext,
        req: ServiceRequest<'_, Cart>,
    ) -> ServiceResult<impl Encodable<Quote> + use<>> {
        quote(&req).map(Response::new).map_err(status)
    }
    async fn place_order(
        &self,
        _: RequestContext,
        req: ServiceRequest<'_, PlaceOrderRequest>,
    ) -> ServiceResult<impl Encodable<Order> + use<>> {
        order(&req).map(Response::new).map_err(status)
    }
    async fn reprice_catalog(
        &self,
        _: RequestContext,
        req: ServiceRequest<'_, RepriceCatalogRequest>,
    ) -> ServiceResult<impl Encodable<Catalog> + use<>> {
        repriced_catalog(&req).map(Response::new).map_err(status)
    }
    async fn watch_prices(
        &self,
        _: RequestContext,
        req: ServiceRequest<'_, WatchPricesRequest>,
    ) -> ServiceResult<ServiceStream<impl Encodable<PriceTick> + use<>>> {
        Response::stream_ok(stream::iter(price_ticks(&req).map_err(status)?.map(Ok)))
    }
    async fn record_events(
        &self,
        _: RequestContext,
        mut events: InboundStream<Event>,
    ) -> ServiceResult<impl Encodable<EventSummary> + use<>> {
        let mut summary = EventSummary {
            checksum: FNV0,
            kind_counts: vec![0; 3],
            ..Default::default()
        };
        while let Some(event) = events.next().await {
            add_event(&mut summary, event?.view()).map_err(status)?;
        }
        Response::ok(summary)
    }
    async fn sync_stock(
        &self,
        _: RequestContext,
        updates: InboundStream<StockUpdate>,
    ) -> ServiceResult<ServiceStream<impl Encodable<StockLevel> + use<>>> {
        let mut stock = Stock::default();
        Response::stream_ok(updates.map(move |update| {
            stock_level(&mut stock, update.map_err(malformed)?.view()).map_err(status)
        }))
    }
}
