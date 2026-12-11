"""Falske arbeidere for runner-testene (må kunne importeres i en spawn-prosess)."""
import os


def fake_worker(chunk_data, p_name, zone, cx, cy, out_dir, domain_size, user_email, q_out, grid_params=None):
    days, idx = chunk_data
    q_out.put(("log", f"chunk {idx}: {len(days)} dager, sone {zone}, domene {domain_size}"))
    rows = []
    for d in days:
        q_out.put(("progress", 1))
        for h in range(24):
            rows.append({"Timestamp": d.replace(hour=h), "Temp_C": 1.0, "Wind_Speed_ms": 2.0})
    q_out.put(("qa_data", (rows, (60.0, 5.0, cx, cy, 0, 0))))
    base = f"MEPS_{days[0]:%Y%m%d}-{days[-1]:%Y%m%d}_{p_name}_{idx:02d}"
    with open(os.path.join(out_dir, base + "_3D.DAT"), "w") as f:
        f.write("3D.DAT\n")
    if grid_params:
        with open(os.path.join(out_dir, base + "_CLOUD.DAT"), "w") as f:
            f.write(f"CLOUD {idx} {grid_params['NX']}\n")
    return f"File {base}_3D.DAT complete."


def fake_forecast(p_name, zone, cx, cy, out_dir, domain_size, user_email, q_out):
    q_out.put(("progress", 1))
    return "Prognose 2026121100 fullført!"
