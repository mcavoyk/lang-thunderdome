///Shorthand for `OwnedView<GetUserRequestView<'static>>`.
pub type OwnedGetUserRequestView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::GetUserRequestView<'static>,
>;
///Shorthand for `OwnedView<UserView<'static>>`.
pub type OwnedUserView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::UserView<'static>,
>;
///Shorthand for `OwnedView<SearchProductsRequestView<'static>>`.
pub type OwnedSearchProductsRequestView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::SearchProductsRequestView<'static>,
>;
///Shorthand for `OwnedView<SearchProductsResponseView<'static>>`.
pub type OwnedSearchProductsResponseView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::SearchProductsResponseView<'static>,
>;
///Shorthand for `OwnedView<CartView<'static>>`.
pub type OwnedCartView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::CartView<'static>,
>;
///Shorthand for `OwnedView<QuoteView<'static>>`.
pub type OwnedQuoteView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::QuoteView<'static>,
>;
///Shorthand for `OwnedView<PlaceOrderRequestView<'static>>`.
pub type OwnedPlaceOrderRequestView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::PlaceOrderRequestView<'static>,
>;
///Shorthand for `OwnedView<OrderView<'static>>`.
pub type OwnedOrderView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::OrderView<'static>,
>;
///Shorthand for `OwnedView<RepriceCatalogRequestView<'static>>`.
pub type OwnedRepriceCatalogRequestView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::RepriceCatalogRequestView<'static>,
>;
///Shorthand for `OwnedView<CatalogView<'static>>`.
pub type OwnedCatalogView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::CatalogView<'static>,
>;
///Shorthand for `OwnedView<WatchPricesRequestView<'static>>`.
pub type OwnedWatchPricesRequestView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::WatchPricesRequestView<'static>,
>;
///Shorthand for `OwnedView<PriceTickView<'static>>`.
pub type OwnedPriceTickView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::PriceTickView<'static>,
>;
///Shorthand for `OwnedView<EventView<'static>>`.
pub type OwnedEventView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::EventView<'static>,
>;
///Shorthand for `OwnedView<EventSummaryView<'static>>`.
pub type OwnedEventSummaryView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::EventSummaryView<'static>,
>;
///Shorthand for `OwnedView<StockUpdateView<'static>>`.
pub type OwnedStockUpdateView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::StockUpdateView<'static>,
>;
///Shorthand for `OwnedView<StockLevelView<'static>>`.
pub type OwnedStockLevelView = ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::StockLevelView<'static>,
>;
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::User>
for crate::proto::arena::shop::v1::__buffa::view::UserView<'_> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self, codec)
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::User>
for ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::UserView<'static>,
> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self.reborrow(), codec)
    }
    /// An `OwnedView` still holds the buffer it was decoded from, so
    /// its large fields can be handed to the response body by
    /// reference count instead of copied. The bare view impl above
    /// cannot do this: it has borrows but no buffer to name.
    fn encode_segments(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::connectrpc::EncodedBody, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body_segments(
            self.reborrow(),
            self.bytes(),
            codec,
        )
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::SearchProductsResponse>
for crate::proto::arena::shop::v1::__buffa::view::SearchProductsResponseView<'_> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self, codec)
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::SearchProductsResponse>
for ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::SearchProductsResponseView<'static>,
> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self.reborrow(), codec)
    }
    /// An `OwnedView` still holds the buffer it was decoded from, so
    /// its large fields can be handed to the response body by
    /// reference count instead of copied. The bare view impl above
    /// cannot do this: it has borrows but no buffer to name.
    fn encode_segments(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::connectrpc::EncodedBody, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body_segments(
            self.reborrow(),
            self.bytes(),
            codec,
        )
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::Quote>
for crate::proto::arena::shop::v1::__buffa::view::QuoteView<'_> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self, codec)
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::Quote>
for ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::QuoteView<'static>,
> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self.reborrow(), codec)
    }
    /// An `OwnedView` still holds the buffer it was decoded from, so
    /// its large fields can be handed to the response body by
    /// reference count instead of copied. The bare view impl above
    /// cannot do this: it has borrows but no buffer to name.
    fn encode_segments(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::connectrpc::EncodedBody, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body_segments(
            self.reborrow(),
            self.bytes(),
            codec,
        )
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::Order>
for crate::proto::arena::shop::v1::__buffa::view::OrderView<'_> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self, codec)
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::Order>
for ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::OrderView<'static>,
> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self.reborrow(), codec)
    }
    /// An `OwnedView` still holds the buffer it was decoded from, so
    /// its large fields can be handed to the response body by
    /// reference count instead of copied. The bare view impl above
    /// cannot do this: it has borrows but no buffer to name.
    fn encode_segments(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::connectrpc::EncodedBody, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body_segments(
            self.reborrow(),
            self.bytes(),
            codec,
        )
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::Catalog>
for crate::proto::arena::shop::v1::__buffa::view::CatalogView<'_> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self, codec)
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::Catalog>
for ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::CatalogView<'static>,
> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self.reborrow(), codec)
    }
    /// An `OwnedView` still holds the buffer it was decoded from, so
    /// its large fields can be handed to the response body by
    /// reference count instead of copied. The bare view impl above
    /// cannot do this: it has borrows but no buffer to name.
    fn encode_segments(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::connectrpc::EncodedBody, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body_segments(
            self.reborrow(),
            self.bytes(),
            codec,
        )
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::PriceTick>
for crate::proto::arena::shop::v1::__buffa::view::PriceTickView<'_> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self, codec)
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::PriceTick>
for ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::PriceTickView<'static>,
> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self.reborrow(), codec)
    }
    /// An `OwnedView` still holds the buffer it was decoded from, so
    /// its large fields can be handed to the response body by
    /// reference count instead of copied. The bare view impl above
    /// cannot do this: it has borrows but no buffer to name.
    fn encode_segments(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::connectrpc::EncodedBody, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body_segments(
            self.reborrow(),
            self.bytes(),
            codec,
        )
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::EventSummary>
for crate::proto::arena::shop::v1::__buffa::view::EventSummaryView<'_> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self, codec)
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::EventSummary>
for ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::EventSummaryView<'static>,
> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self.reborrow(), codec)
    }
    /// An `OwnedView` still holds the buffer it was decoded from, so
    /// its large fields can be handed to the response body by
    /// reference count instead of copied. The bare view impl above
    /// cannot do this: it has borrows but no buffer to name.
    fn encode_segments(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::connectrpc::EncodedBody, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body_segments(
            self.reborrow(),
            self.bytes(),
            codec,
        )
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::StockLevel>
for crate::proto::arena::shop::v1::__buffa::view::StockLevelView<'_> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self, codec)
    }
}
impl ::connectrpc::Encodable<crate::proto::arena::shop::v1::StockLevel>
for ::buffa::view::OwnedView<
    crate::proto::arena::shop::v1::__buffa::view::StockLevelView<'static>,
> {
    fn encode(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::buffa::bytes::Bytes, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body(self.reborrow(), codec)
    }
    /// An `OwnedView` still holds the buffer it was decoded from, so
    /// its large fields can be handed to the response body by
    /// reference count instead of copied. The bare view impl above
    /// cannot do this: it has borrows but no buffer to name.
    fn encode_segments(
        &self,
        codec: ::connectrpc::CodecFormat,
    ) -> ::std::result::Result<::connectrpc::EncodedBody, ::connectrpc::ConnectError> {
        ::connectrpc::__codegen::encode_view_body_segments(
            self.reborrow(),
            self.bytes(),
            codec,
        )
    }
}
/// Full service name for this service.
pub const SHOP_SERVICE_NAME: &str = "arena.shop.v1.Shop";
/// Static [`Spec`](::connectrpc::Spec) for the `GetUser` RPC, as seen by the server; the generated client passes it with [`origin`](::connectrpc::Spec::origin) `Client` (compare across sides with [`Spec::same_method`](::connectrpc::Spec::same_method)).
pub const SHOP_GET_USER_SPEC: ::connectrpc::Spec = ::connectrpc::Spec::server(
        "/arena.shop.v1.Shop/GetUser",
        ::connectrpc::StreamType::Unary,
    )
    .with_idempotency_level(::connectrpc::IdempotencyLevel::Unknown);
/// Static [`Spec`](::connectrpc::Spec) for the `SearchProducts` RPC, as seen by the server; the generated client passes it with [`origin`](::connectrpc::Spec::origin) `Client` (compare across sides with [`Spec::same_method`](::connectrpc::Spec::same_method)).
pub const SHOP_SEARCH_PRODUCTS_SPEC: ::connectrpc::Spec = ::connectrpc::Spec::server(
        "/arena.shop.v1.Shop/SearchProducts",
        ::connectrpc::StreamType::Unary,
    )
    .with_idempotency_level(::connectrpc::IdempotencyLevel::Unknown);
/// Static [`Spec`](::connectrpc::Spec) for the `QuoteCart` RPC, as seen by the server; the generated client passes it with [`origin`](::connectrpc::Spec::origin) `Client` (compare across sides with [`Spec::same_method`](::connectrpc::Spec::same_method)).
pub const SHOP_QUOTE_CART_SPEC: ::connectrpc::Spec = ::connectrpc::Spec::server(
        "/arena.shop.v1.Shop/QuoteCart",
        ::connectrpc::StreamType::Unary,
    )
    .with_idempotency_level(::connectrpc::IdempotencyLevel::Unknown);
/// Static [`Spec`](::connectrpc::Spec) for the `PlaceOrder` RPC, as seen by the server; the generated client passes it with [`origin`](::connectrpc::Spec::origin) `Client` (compare across sides with [`Spec::same_method`](::connectrpc::Spec::same_method)).
pub const SHOP_PLACE_ORDER_SPEC: ::connectrpc::Spec = ::connectrpc::Spec::server(
        "/arena.shop.v1.Shop/PlaceOrder",
        ::connectrpc::StreamType::Unary,
    )
    .with_idempotency_level(::connectrpc::IdempotencyLevel::Unknown);
/// Static [`Spec`](::connectrpc::Spec) for the `RepriceCatalog` RPC, as seen by the server; the generated client passes it with [`origin`](::connectrpc::Spec::origin) `Client` (compare across sides with [`Spec::same_method`](::connectrpc::Spec::same_method)).
pub const SHOP_REPRICE_CATALOG_SPEC: ::connectrpc::Spec = ::connectrpc::Spec::server(
        "/arena.shop.v1.Shop/RepriceCatalog",
        ::connectrpc::StreamType::Unary,
    )
    .with_idempotency_level(::connectrpc::IdempotencyLevel::Unknown);
/// Static [`Spec`](::connectrpc::Spec) for the `WatchPrices` RPC, as seen by the server; the generated client passes it with [`origin`](::connectrpc::Spec::origin) `Client` (compare across sides with [`Spec::same_method`](::connectrpc::Spec::same_method)).
pub const SHOP_WATCH_PRICES_SPEC: ::connectrpc::Spec = ::connectrpc::Spec::server(
        "/arena.shop.v1.Shop/WatchPrices",
        ::connectrpc::StreamType::ServerStream,
    )
    .with_idempotency_level(::connectrpc::IdempotencyLevel::Unknown);
/// Static [`Spec`](::connectrpc::Spec) for the `RecordEvents` RPC, as seen by the server; the generated client passes it with [`origin`](::connectrpc::Spec::origin) `Client` (compare across sides with [`Spec::same_method`](::connectrpc::Spec::same_method)).
pub const SHOP_RECORD_EVENTS_SPEC: ::connectrpc::Spec = ::connectrpc::Spec::server(
        "/arena.shop.v1.Shop/RecordEvents",
        ::connectrpc::StreamType::ClientStream,
    )
    .with_idempotency_level(::connectrpc::IdempotencyLevel::Unknown);
/// Static [`Spec`](::connectrpc::Spec) for the `SyncStock` RPC, as seen by the server; the generated client passes it with [`origin`](::connectrpc::Spec::origin) `Client` (compare across sides with [`Spec::same_method`](::connectrpc::Spec::same_method)).
pub const SHOP_SYNC_STOCK_SPEC: ::connectrpc::Spec = ::connectrpc::Spec::server(
        "/arena.shop.v1.Shop/SyncStock",
        ::connectrpc::StreamType::BidiStream,
    )
    .with_idempotency_level(::connectrpc::IdempotencyLevel::Unknown);
/// Server trait for Shop.
///
/// # Implementing handlers
///
/// Implement methods with plain `async fn`; the returned future satisfies
/// the `Send` bound automatically.
///
/// **Unary and server-streaming requests** arrive as
/// [`ServiceRequest<'_, Req>`](::connectrpc::ServiceRequest): a zero-copy
/// view of the request plus its body, valid for the duration of the call.
/// Fields are read directly (`request.name` is a `&str` into the decoded
/// buffer) and the borrow may be held across `.await` points. Anything
/// that must outlive the call — `tokio::spawn`, channels, server state,
/// or data captured by a returned response stream — takes owned data:
/// call `request.to_owned_message()` (or copy the specific fields)
/// first.
///
/// **Client-streaming and bidi requests** arrive as
/// [`InboundStream<Req>`](::connectrpc::InboundStream) — a
/// `ServiceStream` of [`StreamMessage`](::connectrpc::StreamMessage)s.
/// Each item owns its decoded buffer and is `Send + 'static`, so items
/// can be buffered or moved into spawned tasks; read fields zero-copy
/// through the generated accessor methods (`item.name()`) or `.view()`,
/// convert with `.to_owned_message()`, or yield an item back unchanged —
/// `StreamMessage<M>` implements `Encodable<M>`.
///
/// Request types resolved through `extern_path` (e.g. well-known types
/// from another crate) use the same wrappers; the crate that owns the
/// type must be generated with buffa ≥ 0.9.0 and views enabled so the
/// backing `HasMessageView` impl exists.
///
/// The `impl Encodable<Out>` return bound accepts the owned `Out`, the
/// generated `OutView<'_>` / `OwnedOutView`,
/// [`MaybeBorrowed`](::connectrpc::MaybeBorrowed), or
/// [`PreEncoded`](::connectrpc::PreEncoded) for handlers that encode a
/// non-`'static` view internally and pass the bytes across the handler
/// boundary. View bodies are not emitted for output types mapped via
/// `extern_path` (the impl would be an orphan); return owned for
/// WKT/extern outputs.
///
/// Server-streaming and bidi-streaming methods return
/// `ServiceStream<impl Encodable<Out> + Send + use<Self>>`. The
/// `use<Self>` precise-capturing clause excludes `&self`'s lifetime and
/// the request's lifetime (unary methods use `use<'a, Self>` and may
/// borrow from `&self`), so stream items must be `'static` and cannot
/// borrow from the request. To stream view-encoded data, encode each
/// item inside the stream body and yield
/// [`PreEncoded`](::connectrpc::PreEncoded) — see its `# Streaming
/// example` doc.
#[allow(clippy::type_complexity)]
pub trait Shop: ::std::marker::Send + ::std::marker::Sync + 'static {
    /// Small lookup.
    ///
    /// `'a` lets the response body borrow from `&self` (e.g. server-resident state).
    ///
    /// `request` is borrowed from the request body and is valid for the
    /// duration of the call; message fields are read directly on it
    /// (zero-copy). The response cannot borrow from `request` — use
    /// `.to_owned_message()` (or copy the specific fields) for anything
    /// returned, stored, or moved into `tokio::spawn`.
    fn get_user<'a>(
        &'a self,
        ctx: ::connectrpc::RequestContext,
        request: ::connectrpc::ServiceRequest<
            '_,
            crate::proto::arena::shop::v1::GetUserRequest,
        >,
    ) -> impl ::std::future::Future<
        Output = ::connectrpc::ServiceResult<
            impl ::connectrpc::Encodable<
                crate::proto::arena::shop::v1::User,
            > + ::std::marker::Send + use<'a, Self>,
        >,
    > + ::std::marker::Send;
    /// One page of generated products.
    ///
    /// `'a` lets the response body borrow from `&self` (e.g. server-resident state).
    ///
    /// `request` is borrowed from the request body and is valid for the
    /// duration of the call; message fields are read directly on it
    /// (zero-copy). The response cannot borrow from `request` — use
    /// `.to_owned_message()` (or copy the specific fields) for anything
    /// returned, stored, or moved into `tokio::spawn`.
    fn search_products<'a>(
        &'a self,
        ctx: ::connectrpc::RequestContext,
        request: ::connectrpc::ServiceRequest<
            '_,
            crate::proto::arena::shop::v1::SearchProductsRequest,
        >,
    ) -> impl ::std::future::Future<
        Output = ::connectrpc::ServiceResult<
            impl ::connectrpc::Encodable<
                crate::proto::arena::shop::v1::SearchProductsResponse,
            > + ::std::marker::Send + use<'a, Self>,
        >,
    > + ::std::marker::Send;
    /// Prices a cart: discounts, then tax.
    ///
    /// `'a` lets the response body borrow from `&self` (e.g. server-resident state).
    ///
    /// `request` is borrowed from the request body and is valid for the
    /// duration of the call; message fields are read directly on it
    /// (zero-copy). The response cannot borrow from `request` — use
    /// `.to_owned_message()` (or copy the specific fields) for anything
    /// returned, stored, or moved into `tokio::spawn`.
    fn quote_cart<'a>(
        &'a self,
        ctx: ::connectrpc::RequestContext,
        request: ::connectrpc::ServiceRequest<'_, crate::proto::arena::shop::v1::Cart>,
    ) -> impl ::std::future::Future<
        Output = ::connectrpc::ServiceResult<
            impl ::connectrpc::Encodable<
                crate::proto::arena::shop::v1::Quote,
            > + ::std::marker::Send + use<'a, Self>,
        >,
    > + ::std::marker::Send;
    /// Checks a cart and payment, and returns the resulting order.
    ///
    /// `'a` lets the response body borrow from `&self` (e.g. server-resident state).
    ///
    /// `request` is borrowed from the request body and is valid for the
    /// duration of the call; message fields are read directly on it
    /// (zero-copy). The response cannot borrow from `request` — use
    /// `.to_owned_message()` (or copy the specific fields) for anything
    /// returned, stored, or moved into `tokio::spawn`.
    fn place_order<'a>(
        &'a self,
        ctx: ::connectrpc::RequestContext,
        request: ::connectrpc::ServiceRequest<
            '_,
            crate::proto::arena::shop::v1::PlaceOrderRequest,
        >,
    ) -> impl ::std::future::Future<
        Output = ::connectrpc::ServiceResult<
            impl ::connectrpc::Encodable<
                crate::proto::arena::shop::v1::Order,
            > + ::std::marker::Send + use<'a, Self>,
        >,
    > + ::std::marker::Send;
    /// Changes every price in a nested catalog and returns the whole catalog.
    ///
    /// `'a` lets the response body borrow from `&self` (e.g. server-resident state).
    ///
    /// `request` is borrowed from the request body and is valid for the
    /// duration of the call; message fields are read directly on it
    /// (zero-copy). The response cannot borrow from `request` — use
    /// `.to_owned_message()` (or copy the specific fields) for anything
    /// returned, stored, or moved into `tokio::spawn`.
    fn reprice_catalog<'a>(
        &'a self,
        ctx: ::connectrpc::RequestContext,
        request: ::connectrpc::ServiceRequest<
            '_,
            crate::proto::arena::shop::v1::RepriceCatalogRequest,
        >,
    ) -> impl ::std::future::Future<
        Output = ::connectrpc::ServiceResult<
            impl ::connectrpc::Encodable<
                crate::proto::arena::shop::v1::Catalog,
            > + ::std::marker::Send + use<'a, Self>,
        >,
    > + ::std::marker::Send;
    /// Server streaming: a random walk of prices.
    ///
    /// `request` is borrowed from the request body and is valid for the
    /// duration of the call (until the response stream is returned);
    /// message fields are read directly on it (zero-copy). Data the
    /// returned stream needs must be copied out or converted via
    /// `.to_owned_message()`.
    fn watch_prices(
        &self,
        ctx: ::connectrpc::RequestContext,
        request: ::connectrpc::ServiceRequest<
            '_,
            crate::proto::arena::shop::v1::WatchPricesRequest,
        >,
    ) -> impl ::std::future::Future<
        Output = ::connectrpc::ServiceResult<
            ::connectrpc::ServiceStream<
                impl ::connectrpc::Encodable<
                    crate::proto::arena::shop::v1::PriceTick,
                > + ::std::marker::Send + use<Self>,
            >,
        >,
    > + ::std::marker::Send;
    /// Client streaming: totals over all events.
    ///
    /// `'a` lets the response body borrow from `&self` (e.g. server-resident state).
    ///
    /// Each `requests` item is a [`StreamMessage`](::connectrpc::StreamMessage):
    /// it owns its buffer, is `Send + 'static`, and exposes zero-copy
    /// accessor methods (`item.name()`), `.view()`, and
    /// `.to_owned_message()`.
    fn record_events<'a>(
        &'a self,
        ctx: ::connectrpc::RequestContext,
        requests: ::connectrpc::InboundStream<crate::proto::arena::shop::v1::Event>,
    ) -> impl ::std::future::Future<
        Output = ::connectrpc::ServiceResult<
            impl ::connectrpc::Encodable<
                crate::proto::arena::shop::v1::EventSummary,
            > + ::std::marker::Send + use<'a, Self>,
        >,
    > + ::std::marker::Send;
    /// Two-way streaming: one reply for each update, sent before the client finishes.
    ///
    /// Each `requests` item is a [`StreamMessage`](::connectrpc::StreamMessage):
    /// it owns its buffer, is `Send + 'static`, and exposes zero-copy
    /// accessor methods (`item.name()`), `.view()`, and
    /// `.to_owned_message()`.
    fn sync_stock(
        &self,
        ctx: ::connectrpc::RequestContext,
        requests: ::connectrpc::InboundStream<crate::proto::arena::shop::v1::StockUpdate>,
    ) -> impl ::std::future::Future<
        Output = ::connectrpc::ServiceResult<
            ::connectrpc::ServiceStream<
                impl ::connectrpc::Encodable<
                    crate::proto::arena::shop::v1::StockLevel,
                > + ::std::marker::Send + use<Self>,
            >,
        >,
    > + ::std::marker::Send;
}
/// Extension trait for registering a service implementation with a Router.
///
/// This trait is automatically implemented for all types that implement the service trait.
/// Prefer [`Router::add_service`](::connectrpc::Router::add_service) for
/// top-down registration; `register` remains available for compatibility
/// and cases where the service-first call shape is more convenient.
///
/// # Example
///
/// ```rust,ignore
/// use std::sync::Arc;
///
/// let service = Arc::new(MyServiceImpl);
/// let router = service.register(Router::new());
/// ```
pub trait ShopExt: Shop {
    /// Register this service implementation with a Router.
    ///
    /// Takes ownership of the `Arc<Self>` and returns a new Router with
    /// this service's methods registered.
    fn register(
        self: ::std::sync::Arc<Self>,
        router: ::connectrpc::Router,
    ) -> ::connectrpc::Router;
}
impl<S: Shop> ShopExt for S {
    fn register(
        self: ::std::sync::Arc<Self>,
        router: ::connectrpc::Router,
    ) -> ::connectrpc::Router {
        router
            .route_view(
                SHOP_SERVICE_NAME,
                "GetUser",
                {
                    let svc = ::std::sync::Arc::clone(&self);
                    ::connectrpc::view_handler_fn(move |
                        ctx,
                        req: ::buffa::view::OwnedView<
                            crate::proto::arena::shop::v1::__buffa::view::GetUserRequestView<
                                'static,
                            >,
                        >,
                        format|
                    {
                        let svc = ::std::sync::Arc::clone(&svc);
                        async move {
                            let sreq = ::connectrpc::ServiceRequest::<
                                crate::proto::arena::shop::v1::GetUserRequest,
                            >::from_parts(req.reborrow(), req.bytes());
                            svc.get_user(ctx, sreq)
                                .await?
                                .encode::<crate::proto::arena::shop::v1::User>(format)
                        }
                    })
                },
            )
            .with_spec(SHOP_GET_USER_SPEC)
            .route_view(
                SHOP_SERVICE_NAME,
                "SearchProducts",
                {
                    let svc = ::std::sync::Arc::clone(&self);
                    ::connectrpc::view_handler_fn(move |
                        ctx,
                        req: ::buffa::view::OwnedView<
                            crate::proto::arena::shop::v1::__buffa::view::SearchProductsRequestView<
                                'static,
                            >,
                        >,
                        format|
                    {
                        let svc = ::std::sync::Arc::clone(&svc);
                        async move {
                            let sreq = ::connectrpc::ServiceRequest::<
                                crate::proto::arena::shop::v1::SearchProductsRequest,
                            >::from_parts(req.reborrow(), req.bytes());
                            svc.search_products(ctx, sreq)
                                .await?
                                .encode::<
                                    crate::proto::arena::shop::v1::SearchProductsResponse,
                                >(format)
                        }
                    })
                },
            )
            .with_spec(SHOP_SEARCH_PRODUCTS_SPEC)
            .route_view(
                SHOP_SERVICE_NAME,
                "QuoteCart",
                {
                    let svc = ::std::sync::Arc::clone(&self);
                    ::connectrpc::view_handler_fn(move |
                        ctx,
                        req: ::buffa::view::OwnedView<
                            crate::proto::arena::shop::v1::__buffa::view::CartView<
                                'static,
                            >,
                        >,
                        format|
                    {
                        let svc = ::std::sync::Arc::clone(&svc);
                        async move {
                            let sreq = ::connectrpc::ServiceRequest::<
                                crate::proto::arena::shop::v1::Cart,
                            >::from_parts(req.reborrow(), req.bytes());
                            svc.quote_cart(ctx, sreq)
                                .await?
                                .encode::<crate::proto::arena::shop::v1::Quote>(format)
                        }
                    })
                },
            )
            .with_spec(SHOP_QUOTE_CART_SPEC)
            .route_view(
                SHOP_SERVICE_NAME,
                "PlaceOrder",
                {
                    let svc = ::std::sync::Arc::clone(&self);
                    ::connectrpc::view_handler_fn(move |
                        ctx,
                        req: ::buffa::view::OwnedView<
                            crate::proto::arena::shop::v1::__buffa::view::PlaceOrderRequestView<
                                'static,
                            >,
                        >,
                        format|
                    {
                        let svc = ::std::sync::Arc::clone(&svc);
                        async move {
                            let sreq = ::connectrpc::ServiceRequest::<
                                crate::proto::arena::shop::v1::PlaceOrderRequest,
                            >::from_parts(req.reborrow(), req.bytes());
                            svc.place_order(ctx, sreq)
                                .await?
                                .encode::<crate::proto::arena::shop::v1::Order>(format)
                        }
                    })
                },
            )
            .with_spec(SHOP_PLACE_ORDER_SPEC)
            .route_view(
                SHOP_SERVICE_NAME,
                "RepriceCatalog",
                {
                    let svc = ::std::sync::Arc::clone(&self);
                    ::connectrpc::view_handler_fn(move |
                        ctx,
                        req: ::buffa::view::OwnedView<
                            crate::proto::arena::shop::v1::__buffa::view::RepriceCatalogRequestView<
                                'static,
                            >,
                        >,
                        format|
                    {
                        let svc = ::std::sync::Arc::clone(&svc);
                        async move {
                            let sreq = ::connectrpc::ServiceRequest::<
                                crate::proto::arena::shop::v1::RepriceCatalogRequest,
                            >::from_parts(req.reborrow(), req.bytes());
                            svc.reprice_catalog(ctx, sreq)
                                .await?
                                .encode::<crate::proto::arena::shop::v1::Catalog>(format)
                        }
                    })
                },
            )
            .with_spec(SHOP_REPRICE_CATALOG_SPEC)
            .route_view_server_stream::<
                _,
                _,
                crate::proto::arena::shop::v1::PriceTick,
            >(
                SHOP_SERVICE_NAME,
                "WatchPrices",
                ::connectrpc::view_streaming_handler_fn({
                    let svc = ::std::sync::Arc::clone(&self);
                    move |
                        ctx,
                        req: ::buffa::view::OwnedView<
                            crate::proto::arena::shop::v1::__buffa::view::WatchPricesRequestView<
                                'static,
                            >,
                        >|
                    {
                        let svc = ::std::sync::Arc::clone(&svc);
                        async move {
                            let sreq = ::connectrpc::ServiceRequest::<
                                crate::proto::arena::shop::v1::WatchPricesRequest,
                            >::from_parts(req.reborrow(), req.bytes());
                            svc.watch_prices(ctx, sreq).await
                        }
                    }
                }),
            )
            .with_spec(SHOP_WATCH_PRICES_SPEC)
            .route_view_client_stream(
                SHOP_SERVICE_NAME,
                "RecordEvents",
                ::connectrpc::view_client_streaming_handler_fn({
                    let svc = ::std::sync::Arc::clone(&self);
                    move |ctx, req, format| {
                        let svc = ::std::sync::Arc::clone(&svc);
                        async move {
                            let req = ::connectrpc::dispatcher::codegen::into_stream_messages::<
                                crate::proto::arena::shop::v1::Event,
                            >(req);
                            svc.record_events(ctx, req)
                                .await?
                                .encode::<
                                    crate::proto::arena::shop::v1::EventSummary,
                                >(format)
                        }
                    }
                }),
            )
            .with_spec(SHOP_RECORD_EVENTS_SPEC)
            .route_view_bidi_stream::<
                _,
                _,
                crate::proto::arena::shop::v1::StockLevel,
            >(
                SHOP_SERVICE_NAME,
                "SyncStock",
                ::connectrpc::view_bidi_streaming_handler_fn({
                    let svc = ::std::sync::Arc::clone(&self);
                    move |ctx, req| {
                        let svc = ::std::sync::Arc::clone(&svc);
                        async move {
                            let req = ::connectrpc::dispatcher::codegen::into_stream_messages::<
                                crate::proto::arena::shop::v1::StockUpdate,
                            >(req);
                            svc.sync_stock(ctx, req).await
                        }
                    }
                }),
            )
            .with_spec(SHOP_SYNC_STOCK_SPEC)
    }
}
/// Type-inference marker used by [`Router::add_service`](::connectrpc::Router::add_service).
#[doc(hidden)]
pub struct ShopRegisterMarker;
impl<S: Shop> ::connectrpc::ServiceRegister<ShopRegisterMarker> for ::std::sync::Arc<S> {
    fn register_service(self, router: ::connectrpc::Router) -> ::connectrpc::Router {
        <S as ShopExt>::register(self, router)
    }
}
/// Monomorphic dispatcher for `Shop`.
///
/// Unlike `.register(Router)` which type-erases each method into an `Arc<dyn ErasedHandler>` stored in a `HashMap`, this struct dispatches via a compile-time `match` on method name: no vtable, no hash lookup.
///
/// # Example
///
/// ```rust,ignore
/// use connectrpc::ConnectRpcService;
///
/// let server = ShopServer::new(MyImpl);
/// let service = ConnectRpcService::new(server);
/// // hand `service` to axum/hyper as a fallback_service
/// ```
pub struct ShopServer<T> {
    inner: ::std::sync::Arc<T>,
}
impl<T: Shop> ShopServer<T> {
    /// Wrap a service implementation in a monomorphic dispatcher.
    pub fn new(service: T) -> Self {
        Self {
            inner: ::std::sync::Arc::new(service),
        }
    }
    /// Wrap an already-`Arc`'d service implementation.
    pub fn from_arc(inner: ::std::sync::Arc<T>) -> Self {
        Self { inner }
    }
}
impl<T> ::std::clone::Clone for ShopServer<T> {
    fn clone(&self) -> Self {
        Self {
            inner: ::std::sync::Arc::clone(&self.inner),
        }
    }
}
impl<T: Shop> ::connectrpc::Dispatcher for ShopServer<T> {
    #[inline]
    fn lookup(
        &self,
        path: &str,
    ) -> ::std::option::Option<::connectrpc::dispatcher::codegen::MethodDescriptor> {
        let method = path.strip_prefix("arena.shop.v1.Shop/")?;
        match method {
            "GetUser" => {
                ::std::option::Option::Some(
                    ::connectrpc::dispatcher::codegen::MethodDescriptor::unary(false)
                        .with_spec(SHOP_GET_USER_SPEC),
                )
            }
            "SearchProducts" => {
                ::std::option::Option::Some(
                    ::connectrpc::dispatcher::codegen::MethodDescriptor::unary(false)
                        .with_spec(SHOP_SEARCH_PRODUCTS_SPEC),
                )
            }
            "QuoteCart" => {
                ::std::option::Option::Some(
                    ::connectrpc::dispatcher::codegen::MethodDescriptor::unary(false)
                        .with_spec(SHOP_QUOTE_CART_SPEC),
                )
            }
            "PlaceOrder" => {
                ::std::option::Option::Some(
                    ::connectrpc::dispatcher::codegen::MethodDescriptor::unary(false)
                        .with_spec(SHOP_PLACE_ORDER_SPEC),
                )
            }
            "RepriceCatalog" => {
                ::std::option::Option::Some(
                    ::connectrpc::dispatcher::codegen::MethodDescriptor::unary(false)
                        .with_spec(SHOP_REPRICE_CATALOG_SPEC),
                )
            }
            "WatchPrices" => {
                ::std::option::Option::Some(
                    ::connectrpc::dispatcher::codegen::MethodDescriptor::server_streaming()
                        .with_spec(SHOP_WATCH_PRICES_SPEC),
                )
            }
            "RecordEvents" => {
                ::std::option::Option::Some(
                    ::connectrpc::dispatcher::codegen::MethodDescriptor::client_streaming()
                        .with_spec(SHOP_RECORD_EVENTS_SPEC),
                )
            }
            "SyncStock" => {
                ::std::option::Option::Some(
                    ::connectrpc::dispatcher::codegen::MethodDescriptor::bidi_streaming()
                        .with_spec(SHOP_SYNC_STOCK_SPEC),
                )
            }
            _ => ::std::option::Option::None,
        }
    }
    fn call_unary(
        &self,
        path: &str,
        ctx: ::connectrpc::RequestContext,
        request: ::connectrpc::Payload,
        format: ::connectrpc::CodecFormat,
    ) -> ::connectrpc::dispatcher::codegen::UnaryResult {
        let ::std::option::Option::Some(method) = path
            .strip_prefix("arena.shop.v1.Shop/") else {
            return ::connectrpc::dispatcher::codegen::unimplemented_unary(path);
        };
        let _ = (&ctx, &request, &format);
        match method {
            "GetUser" => {
                let svc = ::std::sync::Arc::clone(&self.inner);
                ::std::boxed::Box::pin(async move {
                    let body = ::connectrpc::dispatcher::codegen::request_proto_bytes::<
                        crate::proto::arena::shop::v1::GetUserRequest,
                    >(request.encoded()?, format)?;
                    let req: crate::proto::arena::shop::v1::__buffa::view::GetUserRequestView<
                        '_,
                    > = ::connectrpc::dispatcher::codegen::decode_borrowed_request_view(
                        &body,
                        ctx.decode_options(),
                    )?;
                    let req = ::connectrpc::ServiceRequest::<
                        crate::proto::arena::shop::v1::GetUserRequest,
                    >::from_parts(&req, &body);
                    svc.get_user(ctx, req)
                        .await?
                        .encode::<crate::proto::arena::shop::v1::User>(format)
                })
            }
            "SearchProducts" => {
                let svc = ::std::sync::Arc::clone(&self.inner);
                ::std::boxed::Box::pin(async move {
                    let body = ::connectrpc::dispatcher::codegen::request_proto_bytes::<
                        crate::proto::arena::shop::v1::SearchProductsRequest,
                    >(request.encoded()?, format)?;
                    let req: crate::proto::arena::shop::v1::__buffa::view::SearchProductsRequestView<
                        '_,
                    > = ::connectrpc::dispatcher::codegen::decode_borrowed_request_view(
                        &body,
                        ctx.decode_options(),
                    )?;
                    let req = ::connectrpc::ServiceRequest::<
                        crate::proto::arena::shop::v1::SearchProductsRequest,
                    >::from_parts(&req, &body);
                    svc.search_products(ctx, req)
                        .await?
                        .encode::<
                            crate::proto::arena::shop::v1::SearchProductsResponse,
                        >(format)
                })
            }
            "QuoteCart" => {
                let svc = ::std::sync::Arc::clone(&self.inner);
                ::std::boxed::Box::pin(async move {
                    let body = ::connectrpc::dispatcher::codegen::request_proto_bytes::<
                        crate::proto::arena::shop::v1::Cart,
                    >(request.encoded()?, format)?;
                    let req: crate::proto::arena::shop::v1::__buffa::view::CartView<
                        '_,
                    > = ::connectrpc::dispatcher::codegen::decode_borrowed_request_view(
                        &body,
                        ctx.decode_options(),
                    )?;
                    let req = ::connectrpc::ServiceRequest::<
                        crate::proto::arena::shop::v1::Cart,
                    >::from_parts(&req, &body);
                    svc.quote_cart(ctx, req)
                        .await?
                        .encode::<crate::proto::arena::shop::v1::Quote>(format)
                })
            }
            "PlaceOrder" => {
                let svc = ::std::sync::Arc::clone(&self.inner);
                ::std::boxed::Box::pin(async move {
                    let body = ::connectrpc::dispatcher::codegen::request_proto_bytes::<
                        crate::proto::arena::shop::v1::PlaceOrderRequest,
                    >(request.encoded()?, format)?;
                    let req: crate::proto::arena::shop::v1::__buffa::view::PlaceOrderRequestView<
                        '_,
                    > = ::connectrpc::dispatcher::codegen::decode_borrowed_request_view(
                        &body,
                        ctx.decode_options(),
                    )?;
                    let req = ::connectrpc::ServiceRequest::<
                        crate::proto::arena::shop::v1::PlaceOrderRequest,
                    >::from_parts(&req, &body);
                    svc.place_order(ctx, req)
                        .await?
                        .encode::<crate::proto::arena::shop::v1::Order>(format)
                })
            }
            "RepriceCatalog" => {
                let svc = ::std::sync::Arc::clone(&self.inner);
                ::std::boxed::Box::pin(async move {
                    let body = ::connectrpc::dispatcher::codegen::request_proto_bytes::<
                        crate::proto::arena::shop::v1::RepriceCatalogRequest,
                    >(request.encoded()?, format)?;
                    let req: crate::proto::arena::shop::v1::__buffa::view::RepriceCatalogRequestView<
                        '_,
                    > = ::connectrpc::dispatcher::codegen::decode_borrowed_request_view(
                        &body,
                        ctx.decode_options(),
                    )?;
                    let req = ::connectrpc::ServiceRequest::<
                        crate::proto::arena::shop::v1::RepriceCatalogRequest,
                    >::from_parts(&req, &body);
                    svc.reprice_catalog(ctx, req)
                        .await?
                        .encode::<crate::proto::arena::shop::v1::Catalog>(format)
                })
            }
            _ => ::connectrpc::dispatcher::codegen::unimplemented_unary(path),
        }
    }
    fn call_server_streaming(
        &self,
        path: &str,
        ctx: ::connectrpc::RequestContext,
        request: ::buffa::bytes::Bytes,
        format: ::connectrpc::CodecFormat,
    ) -> ::connectrpc::dispatcher::codegen::StreamingResult {
        let ::std::option::Option::Some(method) = path
            .strip_prefix("arena.shop.v1.Shop/") else {
            return ::connectrpc::dispatcher::codegen::unimplemented_streaming(path);
        };
        let _ = (&ctx, &request, &format);
        match method {
            "WatchPrices" => {
                let svc = ::std::sync::Arc::clone(&self.inner);
                ::std::boxed::Box::pin(async move {
                    let body = ::connectrpc::dispatcher::codegen::request_proto_bytes::<
                        crate::proto::arena::shop::v1::WatchPricesRequest,
                    >(request, format)?;
                    let req: crate::proto::arena::shop::v1::__buffa::view::WatchPricesRequestView<
                        '_,
                    > = ::connectrpc::dispatcher::codegen::decode_borrowed_request_view(
                        &body,
                        ctx.decode_options(),
                    )?;
                    let req = ::connectrpc::ServiceRequest::<
                        crate::proto::arena::shop::v1::WatchPricesRequest,
                    >::from_parts(&req, &body);
                    let resp = svc.watch_prices(ctx, req).await?;
                    ::std::result::Result::Ok(
                        resp
                            .map_body(|s| ::connectrpc::dispatcher::codegen::encode_response_stream::<
                                crate::proto::arena::shop::v1::PriceTick,
                                _,
                                _,
                            >(s, format)),
                    )
                })
            }
            _ => ::connectrpc::dispatcher::codegen::unimplemented_streaming(path),
        }
    }
    fn call_client_streaming(
        &self,
        path: &str,
        ctx: ::connectrpc::RequestContext,
        requests: ::connectrpc::dispatcher::codegen::RequestStream,
        format: ::connectrpc::CodecFormat,
    ) -> ::connectrpc::dispatcher::codegen::UnaryResult {
        let ::std::option::Option::Some(method) = path
            .strip_prefix("arena.shop.v1.Shop/") else {
            return ::connectrpc::dispatcher::codegen::unimplemented_unary(path);
        };
        let _ = (&ctx, &requests, &format);
        match method {
            "RecordEvents" => {
                let svc = ::std::sync::Arc::clone(&self.inner);
                ::std::boxed::Box::pin(async move {
                    let req_stream = ::connectrpc::dispatcher::codegen::decode_request_stream::<
                        crate::proto::arena::shop::v1::Event,
                    >(requests, format, &ctx);
                    svc.record_events(ctx, req_stream)
                        .await?
                        .encode::<crate::proto::arena::shop::v1::EventSummary>(format)
                })
            }
            _ => ::connectrpc::dispatcher::codegen::unimplemented_unary(path),
        }
    }
    fn call_bidi_streaming(
        &self,
        path: &str,
        ctx: ::connectrpc::RequestContext,
        requests: ::connectrpc::dispatcher::codegen::RequestStream,
        format: ::connectrpc::CodecFormat,
    ) -> ::connectrpc::dispatcher::codegen::StreamingResult {
        let ::std::option::Option::Some(method) = path
            .strip_prefix("arena.shop.v1.Shop/") else {
            return ::connectrpc::dispatcher::codegen::unimplemented_streaming(path);
        };
        let _ = (&ctx, &requests, &format);
        match method {
            "SyncStock" => {
                let svc = ::std::sync::Arc::clone(&self.inner);
                ::std::boxed::Box::pin(async move {
                    let req_stream = ::connectrpc::dispatcher::codegen::decode_request_stream::<
                        crate::proto::arena::shop::v1::StockUpdate,
                    >(requests, format, &ctx);
                    let resp = svc.sync_stock(ctx, req_stream).await?;
                    ::std::result::Result::Ok(
                        resp
                            .map_body(|s| ::connectrpc::dispatcher::codegen::encode_response_stream::<
                                crate::proto::arena::shop::v1::StockLevel,
                                _,
                                _,
                            >(s, format)),
                    )
                })
            }
            _ => ::connectrpc::dispatcher::codegen::unimplemented_streaming(path),
        }
    }
}
/// Client for this service.
///
/// Generic over `T: ClientTransport` whose response body error type
/// converts into `Box<dyn std::error::Error + Send + Sync>` (both built-in
/// transports qualify; a function generic over this client must repeat that
/// bound as `<T::ResponseBody as connectrpc::http_body::Body>::Error:
/// Into<Box<dyn std::error::Error + Send + Sync>>`). For
/// **gRPC** (HTTP/2), use `Http2Connection` — it has honest `poll_ready`
/// and composes with `tower::balance` for multi-connection load balancing.
/// For **Connect over HTTP/1.1** (or unknown protocol), use `HttpClient`.
///
/// # Example (gRPC / HTTP/2)
///
/// ```rust,ignore
/// use connectrpc::client::{Http2Connection, ClientConfig};
/// use connectrpc::Protocol;
///
/// let uri: http::Uri = "http://localhost:8080".parse()?;
/// let conn = Http2Connection::connect_plaintext(uri.clone()).await?.shared(1024);
/// let config = ClientConfig::new(uri).with_protocol(Protocol::Grpc);
///
/// let client = ShopClient::new(conn, config);
/// let response = client.get_user(request).await?;
/// ```
///
/// # Example (Connect / HTTP/1.1 or ALPN)
///
/// ```rust,ignore
/// use connectrpc::client::{HttpClient, ClientConfig};
///
/// let http = HttpClient::plaintext();  // cleartext http:// only
/// let config = ClientConfig::new("http://localhost:8080".parse()?);
///
/// let client = ShopClient::new(http, config);
/// let response = client.get_user(request).await?;
/// ```
///
/// # Working with the response
///
/// Unary calls return [`UnaryResponse<OwnedView<FooView>>`](::connectrpc::client::UnaryResponse).
/// [`view()`](::connectrpc::client::UnaryResponse::view) borrows the response
/// message, so field access is zero-copy:
///
/// ```rust,ignore
/// let resp = client.get_user(request).await?;
/// let name: &str = resp.view().name;  // borrow into the response buffer
/// ```
///
/// If you need the owned struct (e.g. to store or pass by value), use
/// [`into_owned()`](::connectrpc::client::UnaryResponse::into_owned):
///
/// ```rust,ignore
/// let owned = client.get_user(request).await?.into_owned();
/// ```
///
/// [`into_view()`](::connectrpc::client::UnaryResponse::into_view) keeps the
/// zero-copy decoded body (an `OwnedView`) without copying; field access on it
/// goes through `.reborrow()`. Streaming responses yield one
/// [`StreamMessage`](::connectrpc::StreamMessage) per received message from
/// `.message().await` — read fields zero-copy through the generated accessor
/// methods (`msg.name()`) or `.view()`, or convert with `.to_owned_message()`.
#[derive(Clone)]
pub struct ShopClient<T> {
    transport: T,
    config: ::connectrpc::client::ClientConfig,
}
impl<T> ShopClient<T>
where
    T: ::connectrpc::client::ClientTransport,
    <T::ResponseBody as ::connectrpc::http_body::Body>::Error: ::std::convert::Into<
        ::std::boxed::Box<
            dyn ::std::error::Error + ::std::marker::Send + ::std::marker::Sync,
        >,
    >,
{
    /// Create a new client with the given transport and configuration.
    pub fn new(transport: T, config: ::connectrpc::client::ClientConfig) -> Self {
        Self { transport, config }
    }
    /// Get the client configuration.
    pub fn config(&self) -> &::connectrpc::client::ClientConfig {
        &self.config
    }
    /// Get a mutable reference to the client configuration.
    pub fn config_mut(&mut self) -> &mut ::connectrpc::client::ClientConfig {
        &mut self.config
    }
    /// Call the GetUser RPC. Sends a request to /arena.shop.v1.Shop/GetUser.
    pub async fn get_user(
        &self,
        request: crate::proto::arena::shop::v1::GetUserRequest,
    ) -> ::std::result::Result<
        ::connectrpc::client::UnaryResponse<
            ::buffa::view::OwnedView<
                crate::proto::arena::shop::v1::__buffa::view::UserView<'static>,
            >,
        >,
        ::connectrpc::ConnectError,
    > {
        self.get_user_with_options(request, ::connectrpc::client::CallOptions::default())
            .await
    }
    /// Call the GetUser RPC with explicit per-call options. Options override [`ClientConfig`](::connectrpc::client::ClientConfig) defaults.
    pub async fn get_user_with_options(
        &self,
        request: crate::proto::arena::shop::v1::GetUserRequest,
        options: ::connectrpc::client::CallOptions,
    ) -> ::std::result::Result<
        ::connectrpc::client::UnaryResponse<
            ::buffa::view::OwnedView<
                crate::proto::arena::shop::v1::__buffa::view::UserView<'static>,
            >,
        >,
        ::connectrpc::ConnectError,
    > {
        ::connectrpc::client::call_unary(
                &self.transport,
                &self.config,
                SHOP_GET_USER_SPEC.with_origin(::connectrpc::SpecOrigin::Client),
                request,
                options,
            )
            .await
    }
    /// Call the SearchProducts RPC. Sends a request to /arena.shop.v1.Shop/SearchProducts.
    pub async fn search_products(
        &self,
        request: crate::proto::arena::shop::v1::SearchProductsRequest,
    ) -> ::std::result::Result<
        ::connectrpc::client::UnaryResponse<
            ::buffa::view::OwnedView<
                crate::proto::arena::shop::v1::__buffa::view::SearchProductsResponseView<
                    'static,
                >,
            >,
        >,
        ::connectrpc::ConnectError,
    > {
        self.search_products_with_options(
                request,
                ::connectrpc::client::CallOptions::default(),
            )
            .await
    }
    /// Call the SearchProducts RPC with explicit per-call options. Options override [`ClientConfig`](::connectrpc::client::ClientConfig) defaults.
    pub async fn search_products_with_options(
        &self,
        request: crate::proto::arena::shop::v1::SearchProductsRequest,
        options: ::connectrpc::client::CallOptions,
    ) -> ::std::result::Result<
        ::connectrpc::client::UnaryResponse<
            ::buffa::view::OwnedView<
                crate::proto::arena::shop::v1::__buffa::view::SearchProductsResponseView<
                    'static,
                >,
            >,
        >,
        ::connectrpc::ConnectError,
    > {
        ::connectrpc::client::call_unary(
                &self.transport,
                &self.config,
                SHOP_SEARCH_PRODUCTS_SPEC.with_origin(::connectrpc::SpecOrigin::Client),
                request,
                options,
            )
            .await
    }
    /// Call the QuoteCart RPC. Sends a request to /arena.shop.v1.Shop/QuoteCart.
    pub async fn quote_cart(
        &self,
        request: crate::proto::arena::shop::v1::Cart,
    ) -> ::std::result::Result<
        ::connectrpc::client::UnaryResponse<
            ::buffa::view::OwnedView<
                crate::proto::arena::shop::v1::__buffa::view::QuoteView<'static>,
            >,
        >,
        ::connectrpc::ConnectError,
    > {
        self.quote_cart_with_options(
                request,
                ::connectrpc::client::CallOptions::default(),
            )
            .await
    }
    /// Call the QuoteCart RPC with explicit per-call options. Options override [`ClientConfig`](::connectrpc::client::ClientConfig) defaults.
    pub async fn quote_cart_with_options(
        &self,
        request: crate::proto::arena::shop::v1::Cart,
        options: ::connectrpc::client::CallOptions,
    ) -> ::std::result::Result<
        ::connectrpc::client::UnaryResponse<
            ::buffa::view::OwnedView<
                crate::proto::arena::shop::v1::__buffa::view::QuoteView<'static>,
            >,
        >,
        ::connectrpc::ConnectError,
    > {
        ::connectrpc::client::call_unary(
                &self.transport,
                &self.config,
                SHOP_QUOTE_CART_SPEC.with_origin(::connectrpc::SpecOrigin::Client),
                request,
                options,
            )
            .await
    }
    /// Call the PlaceOrder RPC. Sends a request to /arena.shop.v1.Shop/PlaceOrder.
    pub async fn place_order(
        &self,
        request: crate::proto::arena::shop::v1::PlaceOrderRequest,
    ) -> ::std::result::Result<
        ::connectrpc::client::UnaryResponse<
            ::buffa::view::OwnedView<
                crate::proto::arena::shop::v1::__buffa::view::OrderView<'static>,
            >,
        >,
        ::connectrpc::ConnectError,
    > {
        self.place_order_with_options(
                request,
                ::connectrpc::client::CallOptions::default(),
            )
            .await
    }
    /// Call the PlaceOrder RPC with explicit per-call options. Options override [`ClientConfig`](::connectrpc::client::ClientConfig) defaults.
    pub async fn place_order_with_options(
        &self,
        request: crate::proto::arena::shop::v1::PlaceOrderRequest,
        options: ::connectrpc::client::CallOptions,
    ) -> ::std::result::Result<
        ::connectrpc::client::UnaryResponse<
            ::buffa::view::OwnedView<
                crate::proto::arena::shop::v1::__buffa::view::OrderView<'static>,
            >,
        >,
        ::connectrpc::ConnectError,
    > {
        ::connectrpc::client::call_unary(
                &self.transport,
                &self.config,
                SHOP_PLACE_ORDER_SPEC.with_origin(::connectrpc::SpecOrigin::Client),
                request,
                options,
            )
            .await
    }
    /// Call the RepriceCatalog RPC. Sends a request to /arena.shop.v1.Shop/RepriceCatalog.
    pub async fn reprice_catalog(
        &self,
        request: crate::proto::arena::shop::v1::RepriceCatalogRequest,
    ) -> ::std::result::Result<
        ::connectrpc::client::UnaryResponse<
            ::buffa::view::OwnedView<
                crate::proto::arena::shop::v1::__buffa::view::CatalogView<'static>,
            >,
        >,
        ::connectrpc::ConnectError,
    > {
        self.reprice_catalog_with_options(
                request,
                ::connectrpc::client::CallOptions::default(),
            )
            .await
    }
    /// Call the RepriceCatalog RPC with explicit per-call options. Options override [`ClientConfig`](::connectrpc::client::ClientConfig) defaults.
    pub async fn reprice_catalog_with_options(
        &self,
        request: crate::proto::arena::shop::v1::RepriceCatalogRequest,
        options: ::connectrpc::client::CallOptions,
    ) -> ::std::result::Result<
        ::connectrpc::client::UnaryResponse<
            ::buffa::view::OwnedView<
                crate::proto::arena::shop::v1::__buffa::view::CatalogView<'static>,
            >,
        >,
        ::connectrpc::ConnectError,
    > {
        ::connectrpc::client::call_unary(
                &self.transport,
                &self.config,
                SHOP_REPRICE_CATALOG_SPEC.with_origin(::connectrpc::SpecOrigin::Client),
                request,
                options,
            )
            .await
    }
    /// Call the WatchPrices RPC. Sends a request to /arena.shop.v1.Shop/WatchPrices.
    pub async fn watch_prices(
        &self,
        request: crate::proto::arena::shop::v1::WatchPricesRequest,
    ) -> ::std::result::Result<
        ::connectrpc::client::ServerStream<
            T::ResponseBody,
            crate::proto::arena::shop::v1::__buffa::view::PriceTickView<'static>,
        >,
        ::connectrpc::ConnectError,
    > {
        self.watch_prices_with_options(
                request,
                ::connectrpc::client::CallOptions::default(),
            )
            .await
    }
    /// Call the WatchPrices RPC with explicit per-call options. Options override [`ClientConfig`](::connectrpc::client::ClientConfig) defaults.
    pub async fn watch_prices_with_options(
        &self,
        request: crate::proto::arena::shop::v1::WatchPricesRequest,
        options: ::connectrpc::client::CallOptions,
    ) -> ::std::result::Result<
        ::connectrpc::client::ServerStream<
            T::ResponseBody,
            crate::proto::arena::shop::v1::__buffa::view::PriceTickView<'static>,
        >,
        ::connectrpc::ConnectError,
    > {
        ::connectrpc::client::call_server_stream(
                &self.transport,
                &self.config,
                SHOP_WATCH_PRICES_SPEC.with_origin(::connectrpc::SpecOrigin::Client),
                request,
                options,
            )
            .await
    }
    /// Call the RecordEvents RPC. Sends a request to /arena.shop.v1.Shop/RecordEvents.
    ///
    /// `requests` is any `Stream<Item = ...> + Send + 'static` of
    /// request messages (the `ClientRequestStream` bound); messages
    /// are sent as the stream yields them. It backs the request
    /// body, so yield owned messages or feed the call from a
    /// channel-backed stream. For a collection that is already in
    /// hand, wrap it with `::connectrpc::stream_iter(...)`.
    ///
    /// Dropping the returned future cancels the call: the request
    /// body is dropped along with it, so messages the stream had
    /// not yet yielded are never delivered. A caller that needs the
    /// request delivered must drive the call to completion rather
    /// than, say, wrapping it in a `timeout`.
    pub async fn record_events(
        &self,
        requests: impl ::connectrpc::client::ClientRequestStream<
            crate::proto::arena::shop::v1::Event,
        >,
    ) -> ::std::result::Result<
        ::connectrpc::client::UnaryResponse<
            ::buffa::view::OwnedView<
                crate::proto::arena::shop::v1::__buffa::view::EventSummaryView<'static>,
            >,
        >,
        ::connectrpc::ConnectError,
    > {
        self.record_events_with_options(
                requests,
                ::connectrpc::client::CallOptions::default(),
            )
            .await
    }
    /// Call the RecordEvents RPC with explicit per-call options. Options override [`ClientConfig`](::connectrpc::client::ClientConfig) defaults.
    ///
    /// `requests` is any `Stream<Item = ...> + Send + 'static` of
    /// request messages (the `ClientRequestStream` bound); messages
    /// are sent as the stream yields them. It backs the request
    /// body, so yield owned messages or feed the call from a
    /// channel-backed stream. For a collection that is already in
    /// hand, wrap it with `::connectrpc::stream_iter(...)`.
    ///
    /// Dropping the returned future cancels the call: the request
    /// body is dropped along with it, so messages the stream had
    /// not yet yielded are never delivered. A caller that needs the
    /// request delivered must drive the call to completion rather
    /// than, say, wrapping it in a `timeout`.
    pub async fn record_events_with_options(
        &self,
        requests: impl ::connectrpc::client::ClientRequestStream<
            crate::proto::arena::shop::v1::Event,
        >,
        options: ::connectrpc::client::CallOptions,
    ) -> ::std::result::Result<
        ::connectrpc::client::UnaryResponse<
            ::buffa::view::OwnedView<
                crate::proto::arena::shop::v1::__buffa::view::EventSummaryView<'static>,
            >,
        >,
        ::connectrpc::ConnectError,
    > {
        ::connectrpc::client::call_client_stream(
                &self.transport,
                &self.config,
                SHOP_RECORD_EVENTS_SPEC.with_origin(::connectrpc::SpecOrigin::Client),
                requests,
                options,
            )
            .await
    }
    /// Call the SyncStock RPC. Sends a request to /arena.shop.v1.Shop/SyncStock.
    pub async fn sync_stock(
        &self,
    ) -> ::std::result::Result<
        ::connectrpc::client::BidiStream<
            T::ResponseBody,
            crate::proto::arena::shop::v1::StockUpdate,
            crate::proto::arena::shop::v1::__buffa::view::StockLevelView<'static>,
        >,
        ::connectrpc::ConnectError,
    > {
        self.sync_stock_with_options(::connectrpc::client::CallOptions::default()).await
    }
    /// Call the SyncStock RPC with explicit per-call options. Options override [`ClientConfig`](::connectrpc::client::ClientConfig) defaults.
    pub async fn sync_stock_with_options(
        &self,
        options: ::connectrpc::client::CallOptions,
    ) -> ::std::result::Result<
        ::connectrpc::client::BidiStream<
            T::ResponseBody,
            crate::proto::arena::shop::v1::StockUpdate,
            crate::proto::arena::shop::v1::__buffa::view::StockLevelView<'static>,
        >,
        ::connectrpc::ConnectError,
    > {
        ::connectrpc::client::call_bidi_stream(
                &self.transport,
                &self.config,
                SHOP_SYNC_STOCK_SPEC.with_origin(::connectrpc::SpecOrigin::Client),
                options,
            )
            .await
    }
}
