// SPDX-License-Identifier: Apache-2.0
// AEGIS Caddy candidate (COORD-20261214-PO-014, DEC-054): the standard Caddy distribution,
// unchanged, built from the locked module graph in go.mod and go.sum. Same entry point and
// module set as upstream's cmd/caddy/main.go, under Caddy's own licence (Apache-2.0) so that the
// proxy binary keeps upstream's licence terms.
package main

import (
	caddycmd "github.com/caddyserver/caddy/v2/cmd"

	_ "github.com/caddyserver/caddy/v2/modules/standard"
)

func main() { caddycmd.Main() }
