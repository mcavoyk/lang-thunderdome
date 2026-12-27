// Command log-stats prints a summary of a folder of access logs. See SPEC.md.
package main

import (
	"fmt"
	"os"

	"log-stats/internal/scan"
)

func main() {
	if len(os.Args) != 2 {
		fmt.Fprintln(os.Stderr, "usage: log-stats <folder>")
		os.Exit(2)
	}
	stats, err := scan.Folder(os.Args[1])
	if err == nil {
		_, err = os.Stdout.Write(stats.Report())
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "log-stats:", err)
		os.Exit(1)
	}
}
