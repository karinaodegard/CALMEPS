"""Falske arbeidere for runner-testene (må kunne importeres i en spawn-prosess)."""
import os


def fake_worker(chunk_data, p_name, zone, cx, cy, out_dir, domain_size, user_email, q_out, grid_params=None,
                **kw):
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


def write_fake_dat(path, days, nz=3):
    """Minimal 3D.DAT med riktig «hale» (siste time i siste dag) for dat_complete."""
    with open(path, "w") as f:
        f.write("3D.DAT          3.1\n   1\nkommentar\n  0  1  1  1  1  0\n")
        f.write(f"LCC    63.3000   15.0000  63.30  63.30    0.000    0.000   2.500   2   2 {nz:2d}\n")
        for d in days:
            for h in range(24):
                f.write(f"{d:%Y%m%d}{h:02d}0000 surface\n")
                for k in range(nz):
                    f.write(f" level {k}\n")


def fake_worker_resume(chunk_data, p_name, zone, cx, cy, out_dir, domain_size, user_email, q_out, grid_params=None,
                       cache_dir=None, day_budget_s=None, refetch=None):
    """Som core.worker_process når det gjelder gjenopptak: hurtiglager, status og gap-fill.

    Dager i miljøvariabelen CALMEPS_TEST_FEIL (kommaseparert ÅÅÅÅMMDD) «mangler» på serveren.
    Hver hentet dag logges i CALMEPS_TEST_HENTET (fil) så testen ser hva som faktisk ble hentet.
    """
    from calmeps import resume as R

    days, idx = chunk_data[0], chunk_data[1]
    fail = set(filter(None, os.environ.get("CALMEPS_TEST_FEIL", "").split(",")))
    refetch = set(refetch or ())
    gaps, rows = [], []
    for d in days:
        ds = f"{d:%Y%m%d}"
        q_out.put(("progress", 1))
        if ds not in refetch and R.load_day(cache_dir, d) is not None:
            q_out.put(("log", f"cache {ds}"))
        elif ds in fail:
            gaps.append(ds)
            continue
        else:
            with open(os.environ["CALMEPS_TEST_HENTET"], "a") as f:
                f.write(ds + "\n")
            R.save_day(cache_dir, d, {"found": True, "orig_date": d})
        for h in range(24):
            rows.append({"Timestamp": d.replace(hour=h), "Temp_C": 1.0})
    base = f"MEPS_{days[0]:%Y%m%d}-{days[-1]:%Y%m%d}_{p_name}_{idx:02d}"
    fpath = os.path.join(out_dir, base + "_3D.DAT")
    write_fake_dat(fpath, days)
    if cache_dir:
        R.save_qa(cache_dir, days, rows, (60.0, 5.0, cx, cy, 0, 0))
        R.write_status(cache_dir, days, fpath, gaps)
        if not gaps:
            R.drop_days(cache_dir, days)
    q_out.put(("qa_data", (rows, (60.0, 5.0, cx, cy, 0, 0))))
    return f"File {base}_3D.DAT complete."
