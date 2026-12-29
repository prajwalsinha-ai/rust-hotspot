# Rust Hotspot

Use when the owner wants their app faster. Profile first, port only the
slowest function, verify on recorded calls including held-out ones, switch
on per function only if every result matches.

python3 hotspot.py profile app.py
python3 hotspot.py port app.py slow_function
python3 hotspot.py verify app.py slow_function
python3 hotspot.py bench app.py slow_function
python3 hotspot.py toggle slow_function on
