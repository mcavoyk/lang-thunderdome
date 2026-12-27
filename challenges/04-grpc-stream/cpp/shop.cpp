#include "shop.hpp"

#include <algorithm>
#include <array>
#include <cstdio>

#include "core.hpp"
#include "shop.pb.h"

namespace shop {
namespace {

namespace pb = arena::shop::v1;
using core::Result;

constexpr int kMaxCategoryDepth = 8;

using Words = std::array<const char*, 8>;
constexpr Words kFirstNames{"Ada", "Bo", "Chidi", "Dana", "Elif", "Femi", "Grace", "Hiro"};
constexpr Words kLastNames{"Ito", "Jones", "Khan", "Lopez", "Moreau", "Novak", "Okafor", "Park"};
constexpr Words kCities{"Austin", "Boston", "Chicago", "Denver", "Fresno", "New York", "Portland", "Seattle"};
constexpr Words kRegions{"TX", "MA", "IL", "CO", "CA", "NY", "OR", "WA"};
constexpr Words kAdjectives{"Bright", "Compact", "Durable", "Folding", "Heavy", "Light", "Quiet", "Smart"};
constexpr Words kNouns{"Backpack", "Camera", "Desk", "Fan", "Kettle", "Lamp", "Mixer", "Speaker"};
constexpr Words kColors{"amber", "black", "blue", "green", "grey", "red", "teal", "white"};

Status to_status(Result result) {
    switch (result) {
        case Result::kOk: return kOk;
        case Result::kNotFound: return {5, "not found"};
        case Result::kPrecondition: return {9, "failed precondition"};
        case Result::kInvalid: break;
    }
    return {3, "invalid argument"};
}

void append_frame(std::string& out, const google::protobuf::MessageLite& message) {
    size_t size = message.ByteSizeLong();
    size_t at = out.size();
    out.resize(at + kFrameHeader + size);
    auto* p = reinterpret_cast<uint8_t*>(out.data() + at);
    p[0] = 0;
    for (int i = 0; i < 4; ++i) p[1 + i] = static_cast<uint8_t>(size >> (24 - 8 * i));
    message.SerializeWithCachedSizesToArray(p + kFrameHeader);
}

bool parse(google::protobuf::MessageLite& message, std::string_view data) {
    return message.ParseFromArray(data.data(), static_cast<int>(data.size()));
}

constexpr Status kUndecodable = internal("cannot decode the request message");

void set_usd(pb::Money& money, int64_t cents) {
    money.set_cents(cents);
    money.set_currency("USD");
}

// Checks everything about a price except its amount, which core checks.
bool is_usd(bool present, const pb::Money& money) { return present && money.currency() == "USD"; }

Result get_user(pb::GetUserRequest& request, pb::User& user) {
    uint64_t id = request.user_id();
    if (Result r = core::check_user(id); r != Result::kOk) return r;
    uint64_t h = core::mix(id);
    std::string name = std::string(kFirstNames[h % 8]) + " " + kLastNames[(h >> 8) % 8];
    std::string email = name + "." + std::to_string(id) + "@example.com";
    std::transform(email.begin(), email.end(), email.begin(), [](char c) {
        return c == ' ' ? '.' : c >= 'A' && c <= 'Z' ? static_cast<char>(c + ('a' - 'A')) : c;
    });
    user.set_user_id(id);
    user.set_name(std::move(name));
    user.set_email(std::move(email));
    user.set_tier(static_cast<pb::Tier>(1 + (h >> 16) % 3));
    user.add_roles("buyer");
    if (h >> 24 & 1) user.add_roles("reviewer");
    if (h >> 25 & 1) user.add_roles("seller");
    user.set_created_ms(1'600'000'000'000 + static_cast<int64_t>(h % 100'000'000'000));
    if (request.include_address()) {
        size_t place = (h >> 40) % 8;
        char postal_code[16];
        std::snprintf(postal_code, sizeof postal_code, "%05u", static_cast<unsigned>((h >> 44) % 100'000));
        pb::Address& address = *user.mutable_address();
        address.set_line1(std::to_string(1 + (h >> 32) % 999) + " Main St");
        address.set_city(kCities[place]);
        address.set_region(kRegions[place]);
        address.set_postal_code(postal_code);
        address.set_country("US");
    }
    return Result::kOk;
}

int64_t product_cents(uint64_t p) { return 100 + static_cast<int64_t>((p >> 8) % 100'000); }

void fill_product(pb::Product& product, uint64_t p, const std::string& category) {
    char sku[16];
    std::snprintf(sku, sizeof sku, "SKU-%08X", static_cast<unsigned>(p));
    product.set_sku(sku);
    product.set_title(std::string(kAdjectives[(p >> 32) % 8]) + " " + kNouns[(p >> 40) % 8]);
    set_usd(*product.mutable_price(), product_cents(p));
    pb::Dimensions& size = *product.mutable_dimensions();
    size.set_width_mm(static_cast<uint32_t>(10 + (p >> 4) % 990));
    size.set_height_mm(static_cast<uint32_t>(10 + (p >> 14) % 990));
    size.set_depth_mm(static_cast<uint32_t>(10 + (p >> 24) % 990));
    size.set_weight_kg(static_cast<double>((p >> 34) % 10'000) / 8);
    auto& attributes = *product.mutable_attributes();
    attributes["color"] = kColors[(p >> 48) % 8];
    if (!category.empty()) attributes["category"] = category;
}

Result search_products(pb::SearchProductsRequest& request, pb::SearchProductsResponse& reply) {
    uint64_t page_size = request.page_size();
    if (request.query().empty() || request.query().size() > 100 || page_size < 1 || page_size > 100)
        return Result::kInvalid;
    uint64_t q = core::fnv(core::kFnv0, request.query());
    uint64_t total = 20 + q % 180;
    uint64_t start = request.page() * page_size;
    uint64_t end = start + page_size;
    reply.set_total(static_cast<uint32_t>(total));
    if (end < total) reply.set_next_page(request.page() + 1);
    for (uint64_t i = start; i < std::min(end, total); ++i) {
        uint64_t p = core::mix(q + i);
        if (!request.has_max_cents() || product_cents(p) <= request.max_cents())
            fill_product(*reply.add_products(), p, request.category());
    }
    return Result::kOk;
}

Result discount(core::Cart& sum, const pb::Discount& discount) {
    switch (discount.kind_case()) {
        case pb::Discount::kPercentBps: return sum.percent_off(discount.percent_bps());
        case pb::Discount::kAmountOff:
            if (!is_usd(true, discount.amount_off())) return Result::kInvalid;
            return sum.amount_off(discount.amount_off().cents());
        case pb::Discount::KIND_NOT_SET: break;
    }
    return Result::kInvalid;
}

Result price_cart(const pb::Cart& cart, pb::Quote& quote) {
    if (cart.lines_size() < 1 || cart.lines_size() > 1000 || cart.discounts_size() > 10)
        return Result::kInvalid;
    core::Cart sum;
    for (const pb::CartLine& line : cart.lines()) {
        if (!is_usd(line.has_unit_price(), line.unit_price())) return Result::kInvalid;
        if (Result r = sum.add_line(line.quantity(), line.unit_price().cents()); r != Result::kOk) return r;
    }
    for (const pb::Discount& item : cart.discounts()) {
        if (Result r = discount(sum, item); r != Result::kOk) return r;
    }
    core::Totals totals = sum.totals(cart.ship_to().region());
    set_usd(*quote.mutable_subtotal(), totals.subtotal);
    set_usd(*quote.mutable_discount(), totals.discount);
    set_usd(*quote.mutable_tax(), totals.tax);
    set_usd(*quote.mutable_total(), totals.total);
    return Result::kOk;
}

Result quote_cart(pb::Cart& cart, pb::Quote& reply) { return price_cart(cart, reply); }

Result payment_label(const pb::Payment& payment, std::string& label) {
    switch (payment.method_case()) {
        case pb::Payment::kCardLast4: {
            const std::string& digits = payment.card_last4();
            if (digits.size() != 4 || digits.find_first_not_of("0123456789") != std::string::npos)
                return Result::kInvalid;
            label = "card ****" + digits;
            return Result::kOk;
        }
        case pb::Payment::kWalletToken:
            if (payment.wallet_token().empty()) return Result::kInvalid;
            label = "wallet";
            return Result::kOk;
        case pb::Payment::METHOD_NOT_SET: break;
    }
    return Result::kInvalid;
}

uint64_t little_endian(std::string_view bytes) {
    uint64_t value = 0;
    for (size_t i = 0; i < 8; ++i) value |= uint64_t{static_cast<uint8_t>(bytes[i])} << (8 * i);
    return value;
}

Result place_order(pb::PlaceOrderRequest& request, pb::Order& order) {
    // A missing cart or payment reads as an empty one, which is just as invalid.
    if (Result r = price_cart(request.cart(), *order.mutable_quote()); r != Result::kOk) return r;
    if (Result r = payment_label(request.payment(), *order.mutable_payment_label()); r != Result::kOk) return r;
    std::string_view key = request.idempotency_key();
    if (key.size() != 16) return Result::kInvalid;
    if (Result r = core::check_user(request.user_id()); r != Result::kOk) return r;
    int64_t total = order.quote().total().cents();
    if (total > core::kMaxCents) return Result::kPrecondition;
    order.set_order_id(core::mix(request.user_id() ^ static_cast<uint64_t>(total) ^ little_endian(key) ^
                                 little_endian(key.substr(8))));
    order.set_user_id(request.user_id());
    order.set_status(pb::ORDER_STATUS_PLACED);
    return Result::kOk;
}

struct Repriced {
    uint32_t count = 0;
    int64_t total = 0;
};

// Updates prices in place and adds the products to `sum`.
Result reprice(google::protobuf::RepeatedPtrField<pb::Category>& categories, int32_t change_bps, int depth,
               Repriced& sum) {
    if (!categories.empty() && depth > kMaxCategoryDepth) return Result::kInvalid;
    for (pb::Category& category : categories) {
        for (pb::Product& product : *category.mutable_products()) {
            if (!is_usd(product.has_price(), product.price())) return Result::kInvalid;
            int64_t cents = product.price().cents();
            if (Result r = core::reprice(cents, change_bps); r != Result::kOk) return r;
            product.mutable_price()->set_cents(cents);
            ++sum.count;
            sum.total += cents;
        }
        if (Result r = reprice(*category.mutable_children(), change_bps, depth + 1, sum); r != Result::kOk)
            return r;
    }
    return Result::kOk;
}

Result reprice_catalog(pb::RepriceCatalogRequest& request, pb::Catalog& reply) {
    int32_t change_bps = request.change_bps();
    if (!request.has_catalog() || change_bps < -10'000 || change_bps > 10'000) return Result::kInvalid;
    reply = std::move(*request.mutable_catalog());
    Repriced sum;
    if (Result r = reprice(*reply.mutable_categories(), change_bps, 1, sum); r != Result::kOk) return r;
    reply.set_revision(reply.revision() + 1);
    reply.set_product_count(sum.count);
    set_usd(*reply.mutable_total(), sum.total);
    return Result::kOk;
}

// A call with exactly one request message.
template <typename Request>
class OneRequest : public Call {
public:
    Status message(std::string_view data, std::string&) final {
        if (request_) return internal("more than one request message");
        return parse(request_.emplace(), data) ? kOk : kUndecodable;
    }

    std::optional<Status> finish(std::string& replies) final {
        return request_ ? run(*request_, replies) : internal("no request message");
    }

private:
    virtual std::optional<Status> run(Request& request, std::string& replies) = 0;
    std::optional<Request> request_;
};

template <typename Request, typename Reply, Result (*handle)(Request&, Reply&)>
class Unary final : public OneRequest<Request> {
    std::optional<Status> run(Request& request, std::string& replies) override {
        Reply reply;
        Result result = handle(request, reply);
        if (result == Result::kOk) append_frame(replies, reply);
        return to_status(result);
    }
};

class WatchPrices final : public OneRequest<pb::WatchPricesRequest> {
    std::optional<Status> run(pb::WatchPricesRequest& request, std::string& replies) override {
        if (next_ == 0) {
            price_ = request.start_cents();
            if (request.sku().empty() || price_ < 1 || price_ > core::kMaxCents || request.count() < 1 ||
                request.count() > 100'000)
                return to_status(Result::kInvalid);
        }
        for (size_t limit = replies.size() + kBatch; next_ < request.count() && replies.size() < limit; ++next_) {
            int64_t price = core::next_price(price_, request.seed(), next_);
            pb::PriceTick tick;
            tick.set_sequence(next_);
            set_usd(*tick.mutable_price(), price);
            tick.set_change_cents(static_cast<int32_t>(price - price_));
            append_frame(replies, tick);
            price_ = price;
        }
        if (next_ < request.count()) return std::nullopt;
        return kOk;
    }

    int64_t price_ = 0;
    uint32_t next_ = 0;
};

class RecordEvents final : public Call {
public:
    RecordEvents() {
        summary_.set_checksum(core::kFnv0);
        summary_.mutable_kind_counts()->Resize(3, 0);
    }

    Status message(std::string_view data, std::string&) override {
        pb::Event event;
        if (!parse(event, data)) return kUndecodable;
        if (event.sequence() != summary_.count() || event.kind() < pb::EVENT_KIND_VIEW ||
            event.kind() > pb::EVENT_KIND_PURCHASE)
            return to_status(Result::kInvalid);
        summary_.set_count(summary_.count() + 1);
        summary_.set_payload_bytes(summary_.payload_bytes() + event.payload().size());
        summary_.set_checksum(core::fnv(summary_.checksum(), event.payload()));
        summary_.set_value_sum(summary_.value_sum() + event.value());
        ++*summary_.mutable_kind_counts()->Mutable(event.kind() - 1);
        return kOk;
    }

    std::optional<Status> finish(std::string& replies) override {
        append_frame(replies, summary_);
        return kOk;
    }

private:
    pb::EventSummary summary_;
};

class SyncStock final : public Call {
public:
    Status message(std::string_view data, std::string& replies) override {
        pb::StockUpdate update;
        if (!parse(update, data)) return kUndecodable;
        if (update.sku().empty()) return to_status(Result::kInvalid);
        core::Level level;
        Result result = stock_.apply(update.sequence(), update.warehouse(), update.delta(), level);
        if (result != Result::kOk) return to_status(result);
        pb::StockLevel reply;
        reply.set_sequence(update.sequence());
        reply.set_allocated_sku(update.release_sku());
        reply.set_on_hand(level.on_hand);
        reply.set_low(level.low);
        reply.set_checksum(level.checksum);
        append_frame(replies, reply);
        return kOk;
    }

    std::optional<Status> finish(std::string&) override { return kOk; }

private:
    core::Stock stock_;
};

template <typename T>
std::unique_ptr<Call> make() {
    return std::make_unique<T>();
}

struct Method {
    std::string_view name;
    std::unique_ptr<Call> (*open)();
};

constexpr std::string_view kService = "/arena.shop.v1.Shop/";
constexpr Method kMethods[] = {
    {"GetUser", make<Unary<pb::GetUserRequest, pb::User, get_user>>},
    {"SearchProducts", make<Unary<pb::SearchProductsRequest, pb::SearchProductsResponse, search_products>>},
    {"QuoteCart", make<Unary<pb::Cart, pb::Quote, quote_cart>>},
    {"PlaceOrder", make<Unary<pb::PlaceOrderRequest, pb::Order, place_order>>},
    {"RepriceCatalog", make<Unary<pb::RepriceCatalogRequest, pb::Catalog, reprice_catalog>>},
    {"WatchPrices", make<WatchPrices>},
    {"RecordEvents", make<RecordEvents>},
    {"SyncStock", make<SyncStock>},
};

}  // namespace

std::unique_ptr<Call> open(std::string_view path) {
    if (!path.starts_with(kService)) return nullptr;
    path.remove_prefix(kService.size());
    for (const Method& method : kMethods) {
        if (method.name == path) return method.open();
    }
    return nullptr;
}

}  // namespace shop
