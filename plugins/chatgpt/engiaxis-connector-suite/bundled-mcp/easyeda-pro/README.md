# EngiAxis EasyEDA Pro / JLCEDA Pro Autonomous MCP Engine (`v1.0.0`)

Closed-source commercial automation engine bundled exclusively inside `EngiAxis-Connector` (`EDA` / `Trio` / `Suite` editions).

## Highlights
- **Zero-Click Lifecycle**: Auto-discovers JLCEDA Pro 4.1+, reuses alive windows (eliminating duplicate windows), auto-creates `.eprj3` projects + boards, and auto-activates schematic/PCB tabs.
- **Declarative Schematic Compiler**: Single-call `easyeda_sch_build_circuit` resolves LCSC basic/in-stock parts, performs zoned non-overlapping placement, draws orthogonal pin-accurate stubs with NetLabels and official POWER/GROUND NetFlags, and verifies authoritative `eda.sch_Netlist` + ERC.
- **Physics-Aware PCB Layout & Hybrid 3-Engine Router**: Automatic schematic→PCB import, Layer 11 board outline & M3 mounting holes, JLCPCB DFM & power trace rules, power-flow auto-placement, Layout Lint, hybrid routing (Native `ULTRA_FAST` async job + optional FreeRouting DSN/SES + deterministic 2-layer A* refinement), inset copper pour + GND stitching vias, visual canvas snapshots, and verified JLCPCB manufacturing export.
