package parser

import (
	"strings"
	"testing"
)

const valid = "2026-12-27T16:33:17.482Z INFO api-gateway GET /v1/users/48213 200 1834us 5120b"

func parse(line string) (Record, string, bool) {
	var key Key
	rec, ok := Parse([]byte(line), &key)
	return rec, string(key.Bytes()), ok
}

func TestValid(t *testing.T) {
	rec, key, ok := parse(valid)
	want := Record{Time: 20261227163317482, Status: 200, Latency: 1834, Size: 5120, Level: 1}
	if !ok || rec != want || key != "api-gateway\tGET\t/v1/users/:id" {
		t.Fatalf("got %+v %q %v", rec, key, ok)
	}
}

func TestLimits(t *testing.T) {
	service := strings.Repeat("a", 32)
	for path, route := range map[string]string{
		"/1/22/333/4444/5/6/7/8":       strings.Repeat("/:id", 8),
		"/" + strings.Repeat("9", 127): "/:id",
		"/" + strings.Repeat("z", 127): "/" + strings.Repeat("z", 127),
		"/v1/1a/-/0":                   "/v1/1a/-/:id",
	} {
		_, key, ok := parse("0000-01-31T23:59:59.999Z ERROR " + service + " DELETE " + path + " 599 0us 999999999b")
		if !ok || key != service+"\tDELETE\t"+route {
			t.Errorf("%s: got %q %v", path, key, ok)
		}
	}
}

func TestMalformed(t *testing.T) {
	for _, change := range [][2]string{
		{"2026-12", "2026-13"}, {"2026-12", "2026-00"}, {"-27T", "-32T"}, {"-27T", "-00T"}, {"T16", "T24"},
		{":33:", ":60:"}, {":17.", ":60."}, {"Z INFO", "INFO"}, {"482Z", "48Z"}, {"INFO", "TRACE"},
		{"INFO", "info"}, {"api", "Api"}, {"api", "9api"}, {"api-gateway", strings.Repeat("a", 33)},
		{"GET", "HEAD"}, {"/v1/users/48213", "/"}, {"/v1/users", "//users"}, {"48213 ", "48213/ "},
		{"/v1/users/48213", "/" + strings.Repeat("9", 128)}, {"/v1", "/1/2/3/4/5/6/v1"}, {"/v1", "/v%31"},
		{" 200", " 099"}, {" 200", " 600"}, {" 200", " 20"}, {" 200", " 2000"}, {"1834us", "us"},
		{"1834us", "01834us"}, {"1834us", "1000000000us"}, {"1834us", "+1us"}, {"us ", "ms "}, {"5120b", "00b"},
		{"5120b", "5120"}, {"5120b", "5120b "}, {"5120b", "5120b\r"}, {" GET", "  GET"}, {" GET", "\tGET"},
	} {
		line := strings.Replace(valid, change[0], change[1], 1)
		if _, _, ok := parse(line); ok || line == valid {
			t.Errorf("accepted %q", line)
		}
	}
	for n := range len(valid) {
		if _, _, ok := parse(valid[:n]); ok {
			t.Errorf("accepted the first %d bytes", n)
		}
	}
}
