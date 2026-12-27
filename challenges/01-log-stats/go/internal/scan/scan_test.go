package scan

import (
	"os"
	"path/filepath"
	"testing"
)

const fileA = `2026-12-27T16:33:17.482Z INFO api-gateway GET /v1/users/48213 200 1834us 5120b
2026-12-27T16:33:17.483Z ERROR billing POST /v1/invoices 503 90412us 312b
2026-12-27T16:33:17.485Z INFO api-gateway GET /v1/users/7 200 950us 4096b
2026-12-27T16:33:17.480Z WARN api-gateway GET /v1/users/99/orders 404 15us 0b
2026-12-27T16:33:17.490Z INFO billing POST /v1/invoices 201 2100us 88b
`

const fileB = `2026-12-27T16:33:17.491Z INFO api-gateway GET /v1/users/48213 200 us 5120b
2026-12-27T16:33:17.492Z TRACE billing GET /v1/invoices 200 10us 10b
2026-12-27T16:33:17.493Z INFO billing  GET /v1/invoices 200 10us 10b

2026-12-27T16:33:17.494Z DEBUG search GET /v2/query 599 0us 999999999b
2026-12-27T16:33:17.495Z INFO search GET /v2/query 200 007us 1b
2026-12-27T24:00:00.000Z INFO search GET /v2/query 200 7us 1b
`

const expected = "files\t2\nlines\t12\nvalid\t6\nmalformed\t6\n" +
	"first\t2026-12-27T16:33:17.480Z\nlast\t2026-12-27T16:33:17.494Z\n" +
	"DEBUG\t1\nINFO\t3\nWARN\t1\nERROR\t1\n" +
	"service\tmethod\troute\tcount\terrors\tbytes\tavg_us\tp99_us\tmax_us\n" +
	"api-gateway\tGET\t/v1/users/:id\t2\t0\t9216\t1392\t1792\t1834\n" +
	"billing\tPOST\t/v1/invoices\t2\t1\t400\t46256\t90112\t90412\n" +
	"api-gateway\tGET\t/v1/users/:id/orders\t1\t0\t0\t15\t15\t15\n" +
	"search\tGET\t/v2/query\t1\t1\t999999999\t0\t0\t0\n"

func TestWorkedExample(t *testing.T) {
	dir := t.TempDir()
	for name, text := range map[string]string{"a.log": fileA, "b.log": fileB} {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(text), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	s, err := Folder(dir)
	if err != nil {
		t.Fatal(err)
	}
	if got := string(s.Report()); got != expected {
		t.Errorf("got:\n%s", got)
	}
}
