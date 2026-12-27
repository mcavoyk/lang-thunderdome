// Package shop implements the Shop service: it checks messages, calls core and builds replies.
package shop

import (
	"context"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"strings"

	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	"grpc-stream/internal/core"
	pb "grpc-stream/internal/shoppb"
)

const maxCategoryDepth = 8

var (
	firstNames = [8]string{"Ada", "Bo", "Chidi", "Dana", "Elif", "Femi", "Grace", "Hiro"}
	lastNames  = [8]string{"Ito", "Jones", "Khan", "Lopez", "Moreau", "Novak", "Okafor", "Park"}
	cities     = [8]string{"Austin", "Boston", "Chicago", "Denver", "Fresno", "New York", "Portland", "Seattle"}
	regions    = [8]string{"TX", "MA", "IL", "CO", "CA", "NY", "OR", "WA"}
	adjectives = [8]string{"Bright", "Compact", "Durable", "Folding", "Heavy", "Light", "Quiet", "Smart"}
	nouns      = [8]string{"Backpack", "Camera", "Desk", "Fan", "Kettle", "Lamp", "Mixer", "Speaker"}
	colors     = [8]string{"amber", "black", "blue", "green", "grey", "red", "teal", "white"}
)

type Service struct {
	pb.UnimplementedShopServer
}

func toStatus(err error) error {
	switch {
	case errors.Is(err, core.ErrNotFound):
		return status.Error(codes.NotFound, err.Error())
	case errors.Is(err, core.ErrPrecondition):
		return status.Error(codes.FailedPrecondition, err.Error())
	default:
		return status.Error(codes.InvalidArgument, err.Error())
	}
}

func usd(cents int64) *pb.Money {
	return &pb.Money{Cents: cents, Currency: "USD"}
}

// price checks everything about a Money except its amount, which core checks.
func price(m *pb.Money) (int64, error) {
	if m == nil || m.Currency != "USD" {
		return 0, core.ErrInvalid
	}
	return m.Cents, nil
}

func (Service) GetUser(_ context.Context, req *pb.GetUserRequest) (*pb.User, error) {
	if err := core.CheckUser(req.UserId); err != nil {
		return nil, toStatus(err)
	}
	h := core.Mix(req.UserId)
	first, last := firstNames[h%8], lastNames[(h>>8)%8]
	roles := append(make([]string, 0, 3), "buyer")
	if h>>24&1 == 1 {
		roles = append(roles, "reviewer")
	}
	if h>>25&1 == 1 {
		roles = append(roles, "seller")
	}
	user := &pb.User{
		UserId:    req.UserId,
		Name:      first + " " + last,
		Email:     strings.ToLower(fmt.Sprintf("%s.%s.%d@example.com", first, last, req.UserId)),
		Tier:      pb.Tier(1 + (h>>16)%3),
		Roles:     roles,
		CreatedMs: 1_600_000_000_000 + int64(h%100_000_000_000),
	}
	if req.IncludeAddress {
		place := (h >> 40) % 8
		user.Address = &pb.Address{
			Line1:      fmt.Sprintf("%d Main St", 1+(h>>32)%999),
			City:       cities[place],
			Region:     regions[place],
			PostalCode: fmt.Sprintf("%05d", (h>>44)%100_000),
			Country:    "US",
		}
	}
	return user, nil
}

func product(p uint64, category string) *pb.Product {
	attributes := map[string]string{"color": colors[(p>>48)%8]}
	if category != "" {
		attributes["category"] = category
	}
	return &pb.Product{
		Sku:   fmt.Sprintf("SKU-%08X", uint32(p)),
		Title: adjectives[(p>>32)%8] + " " + nouns[(p>>40)%8],
		Price: usd(100 + int64((p>>8)%100_000)),
		Dimensions: &pb.Dimensions{
			WidthMm:  uint32(10 + (p>>4)%990),
			HeightMm: uint32(10 + (p>>14)%990),
			DepthMm:  uint32(10 + (p>>24)%990),
			WeightKg: float64((p>>34)%10_000) / 8,
		},
		Attributes: attributes,
	}
}

func (Service) SearchProducts(_ context.Context, req *pb.SearchProductsRequest) (*pb.SearchProductsResponse, error) {
	if len(req.Query) < 1 || len(req.Query) > 100 || req.PageSize < 1 || req.PageSize > 100 {
		return nil, toStatus(core.ErrInvalid)
	}
	q := core.FNV(core.FNV0, req.Query)
	total := 20 + q%180
	start := uint64(req.Page) * uint64(req.PageSize)
	end := start + uint64(req.PageSize)
	reply := &pb.SearchProductsResponse{Total: uint32(total)}
	if end < total {
		reply.NextPage = req.Page + 1
	}
	for i := start; i < min(end, total); i++ {
		item := product(core.Mix(q+i), req.Category)
		if req.MaxCents == nil || item.Price.Cents <= *req.MaxCents {
			reply.Products = append(reply.Products, item)
		}
	}
	return reply, nil
}

func quote(cart *pb.Cart) (*pb.Quote, error) {
	if cart == nil || len(cart.Lines) < 1 || len(cart.Lines) > 1000 || len(cart.Discounts) > 10 {
		return nil, core.ErrInvalid
	}
	var sum core.Cart
	for _, line := range cart.Lines {
		cents, err := price(line.UnitPrice)
		if err != nil {
			return nil, err
		}
		if err := sum.AddLine(line.Quantity, cents); err != nil {
			return nil, err
		}
	}
	for _, discount := range cart.Discounts {
		var err error
		switch kind := discount.Kind.(type) {
		case *pb.Discount_PercentBps:
			err = sum.PercentOff(kind.PercentBps)
		case *pb.Discount_AmountOff:
			var cents int64
			if cents, err = price(kind.AmountOff); err == nil {
				err = sum.AmountOff(cents)
			}
		default:
			err = core.ErrInvalid
		}
		if err != nil {
			return nil, err
		}
	}
	t := sum.Totals(cart.ShipTo.GetRegion())
	return &pb.Quote{Subtotal: usd(t.Subtotal), Discount: usd(t.Discount), Tax: usd(t.Tax), Total: usd(t.Total)}, nil
}

func (Service) QuoteCart(_ context.Context, cart *pb.Cart) (*pb.Quote, error) {
	q, err := quote(cart)
	if err != nil {
		return nil, toStatus(err)
	}
	return q, nil
}

func paymentLabel(payment *pb.Payment) (string, error) {
	switch method := payment.GetMethod().(type) {
	case *pb.Payment_CardLast4:
		if len(method.CardLast4) != 4 || strings.Trim(method.CardLast4, "0123456789") != "" {
			return "", core.ErrInvalid
		}
		return "card ****" + method.CardLast4, nil
	case *pb.Payment_WalletToken:
		if method.WalletToken == "" {
			return "", core.ErrInvalid
		}
		return "wallet", nil
	default:
		return "", core.ErrInvalid
	}
}

func (Service) PlaceOrder(_ context.Context, req *pb.PlaceOrderRequest) (*pb.Order, error) {
	q, err := quote(req.Cart)
	if err != nil {
		return nil, toStatus(err)
	}
	label, err := paymentLabel(req.Payment)
	if err != nil {
		return nil, toStatus(err)
	}
	if len(req.IdempotencyKey) != 16 {
		return nil, toStatus(core.ErrInvalid)
	}
	if err := core.CheckUser(req.UserId); err != nil {
		return nil, toStatus(err)
	}
	total := q.Total.Cents
	if total > core.MaxCents {
		return nil, toStatus(core.ErrPrecondition)
	}
	a := binary.LittleEndian.Uint64(req.IdempotencyKey[:8])
	b := binary.LittleEndian.Uint64(req.IdempotencyKey[8:])
	return &pb.Order{
		OrderId:      core.Mix(req.UserId ^ uint64(total) ^ a ^ b),
		UserId:       req.UserId,
		Status:       pb.OrderStatus_ORDER_STATUS_PLACED,
		Quote:        q,
		PaymentLabel: label,
	}, nil
}

// reprice updates prices in place and returns the number of products and their new total.
func reprice(categories []*pb.Category, changeBps int32, depth int) (count uint32, total int64, err error) {
	if len(categories) > 0 && depth > maxCategoryDepth {
		return 0, 0, core.ErrInvalid
	}
	for _, category := range categories {
		for _, item := range category.Products {
			cents, err := price(item.Price)
			if err != nil {
				return 0, 0, err
			}
			if cents, err = core.Reprice(cents, changeBps); err != nil {
				return 0, 0, err
			}
			item.Price.Cents = cents
			count++
			total += cents
		}
		c, t, err := reprice(category.Children, changeBps, depth+1)
		if err != nil {
			return 0, 0, err
		}
		count += c
		total += t
	}
	return count, total, nil
}

func (Service) RepriceCatalog(_ context.Context, req *pb.RepriceCatalogRequest) (*pb.Catalog, error) {
	catalog := req.Catalog
	if catalog == nil || req.ChangeBps < -10_000 || req.ChangeBps > 10_000 {
		return nil, toStatus(core.ErrInvalid)
	}
	count, total, err := reprice(catalog.Categories, req.ChangeBps, 1)
	if err != nil {
		return nil, toStatus(err)
	}
	catalog.Revision++
	catalog.ProductCount = count
	catalog.Total = usd(total)
	return catalog, nil
}

func (Service) WatchPrices(req *pb.WatchPricesRequest, stream grpc.ServerStreamingServer[pb.PriceTick]) error {
	price := req.StartCents
	if req.Sku == "" || price < 1 || price > core.MaxCents || req.Count < 1 || req.Count > 100_000 {
		return toStatus(core.ErrInvalid)
	}
	for i := range req.Count {
		next := core.NextPrice(price, req.Seed, uint64(i))
		if err := stream.Send(&pb.PriceTick{Sequence: i, Price: usd(next), ChangeCents: int32(next - price)}); err != nil {
			return err
		}
		price = next
	}
	return nil
}

func (Service) RecordEvents(stream grpc.ClientStreamingServer[pb.Event, pb.EventSummary]) error {
	summary := &pb.EventSummary{Checksum: core.FNV0, KindCounts: make([]uint32, 3)}
	for {
		event, err := stream.Recv()
		if errors.Is(err, io.EOF) {
			return stream.SendAndClose(summary)
		}
		if err != nil {
			return err
		}
		if event.Sequence != summary.Count || event.Kind < pb.EventKind_EVENT_KIND_VIEW || event.Kind > pb.EventKind_EVENT_KIND_PURCHASE {
			return toStatus(core.ErrInvalid)
		}
		summary.Count++
		summary.PayloadBytes += uint64(len(event.Payload))
		summary.Checksum = core.FNV(summary.Checksum, event.Payload)
		summary.ValueSum += event.Value
		summary.KindCounts[event.Kind-1]++
	}
}

func (Service) SyncStock(stream grpc.BidiStreamingServer[pb.StockUpdate, pb.StockLevel]) error {
	var stock core.Stock
	for {
		update, err := stream.Recv()
		if errors.Is(err, io.EOF) {
			return nil
		}
		if err != nil {
			return err
		}
		if update.Sku == "" {
			return toStatus(core.ErrInvalid)
		}
		level, err := stock.Apply(update.Sequence, update.Warehouse, update.Delta)
		if err != nil {
			return toStatus(err)
		}
		// Once the reader falls behind and the send buffer is full, Send waits, which also stops
		// the reads above.
		if err := stream.Send(&pb.StockLevel{
			Sequence: update.Sequence,
			Sku:      update.Sku,
			OnHand:   level.OnHand,
			Low:      level.Low,
			Checksum: level.Checksum,
		}); err != nil {
			return err
		}
	}
}
