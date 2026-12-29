# Rust Hotspot

Use when the owner wants their app faster. Profile first, port only the
slowest function, verify on recorded calls including held-out ones,
switch on per function only if every result matches.

python3 -m rust_hotspot profile app.py
python3 -m rust_hotspot sample app.py
python3 -m rust_hotspot port app.py slow_function
python3 -m rust_hotspot compile app.py slow_function --call '[20]'
python3 -m rust_hotspot verify app.py slow_function
python3 -m rust_hotspot bench app.py slow_function
python3 -m rust_hotspot toggle slow_function on

Never toggle on without a passing verify. The MCP server enforces this:
python3 -m rust_hotspot mcp
