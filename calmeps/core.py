# ==================================================================================
# CALMEPS – uttrekk av MEPS-data (MET Norway) til CALMET 3D.DAT og CLOUD.DAT
# ==================================================================================
# Versjon 2.1.0
#
# Henter MEPS 2,5 km fra MET Norways THREDDS-arkiv (OPeNDAP) for et kvadratisk område
# rundt et senterpunkt, interpolerer til faste høyder og skriver:
#   <prosjekt>_..._3D.DAT      CALMET 3D.DAT (M3DDAT)
#   <prosjekt>_..._CLOUD.DAT   gridded CLOUD.DAT (MCLOUD=2) på CALMET-gitteret, når
#                              gitteret er oppgitt (grid_params, f.eks. fra CALMET.inp)
#   QA_Data_<prosjekt>.xlsx    tidsserie i punktet nærmest senteret (lages av runner.py)
#   *_snowmap.npy / *_snowmap_grid.npz   snødekke per MEPS-celle med UTM-koordinater
#
# MET Norway krever at klienten identifiserer seg. E-postadressen sendes som HTTP User-Agent
# (settes direkte i netCDF-biblioteket og i .dodsrc i utmappen).
# ==================================================================================
import os
import random
import time
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import xarray as xr
from pyproj import Transformer

VERSION = "2.2.0"


def solar_elevation(dt_utc, lat, lon):
    """Solhøyde (grader) for et tidspunkt i UTC (NOAA-tilnærming, nøyaktig til ca. 0,5°)."""
    import math
    doy = dt_utc.timetuple().tm_yday
    hour = dt_utc.hour + dt_utc.minute / 60.0
    g = 2.0 * math.pi / 365.0 * (doy - 1 + (hour - 12) / 24.0)
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    tst = hour * 60.0 + eqt + 4.0 * lon          # sann soltid (minutter)
    ha = math.radians(tst / 4.0 - 180.0)
    la = math.radians(lat)
    cz = math.sin(la) * math.sin(decl) + math.cos(la) * math.cos(decl) * math.cos(ha)
    return math.degrees(math.asin(max(-1.0, min(1.0, cz))))


def calculate_pg_class(ws, cl_10, dt, lat=None, lon=None):
    """
    Estimerer Pasquill-Gifford (PG) klasse ved hjelp av en forbedret Turner-metode.
    Input: ws (m/s), cl_10 (0-10), dt (datetime i UTC), lat/lon (grader) for solhøyden
    Retur: 1(A), 2(B), 3(C), 4(D), 5(E), 6(F)

    Med lat/lon avgjør solhøyden om det er dag, og lav sol begrenser innstrålingen
    (Turner: under 15° svak, 15–35° høyst moderat). Uten lat/lon brukes kl. 6–18 som dag.
    """
    if lat is not None and lon is not None:
        elev = solar_elevation(dt, lat, lon)
        is_day = elev > 0.0
        max_idx = 1 if elev < 15.0 else (2 if elev < 35.0 else 3)
    else:
        is_day = 6 <= dt.hour <= 18
        max_idx = 3
    
    if is_day:
        # Strålingsindeks basert på skydekke
        if cl_10 >= 8: rad_idx = 1    # Svak (overskyet)
        elif cl_10 >= 5: rad_idx = 2  # Moderat (delvis skyet)
        else: rad_idx = 3             # Sterk (klart)
        rad_idx = min(rad_idx, max_idx)
        
        if ws < 2: return 3 if rad_idx==1 else (2 if rad_idx==2 else 1)
        elif ws < 3: return 3 if rad_idx==1 else (2 if rad_idx==2 else 1)
        elif ws < 5: return 4 if rad_idx==1 else (3 if rad_idx==2 else 2)
        elif ws < 6: return 4 if rad_idx==1 else (4 if rad_idx==2 else 3)
        else: return 4
    else:
        # Natt
        if cl_10 >= 5: return 4 if ws > 3 else 5
        else: return 6 if ws < 2 else (5 if ws < 3 else 4)

def parse_calmet_inp(filepath):
    import re
    params = {}
    with open(filepath, 'r', encoding='latin1') as f:
        text = f.read()
    for key in ['NX', 'NY', 'XORIGKM', 'YORIGKM', 'DGRIDKM', 'IUTMZN']:
        match = re.search(r'!\s*' + key + r'\s*=\s*([0-9\.\-]+)\s*!', text)
        if match:
            params[key] = float(match.group(1))
    return params

def write_clouddat_file_interp(fn, tm, clouds, ceil, meps_x, meps_y, params):
    """Gridded CLOUD.DAT (MCLOUD=2).

    Tid: CALMET leser CLOUD.DAT i lokal standardtid (ABTZ) og finner posten med samme
    sluttid som tidssteget (RDCLDN i CALMET.FOR). MEPS-tidene (tm) er i UTC. Posten for
    MEPS-tiden t (UTC) gjelder perioden som slutter ved t i lokal tid, dvs. begynner ved
    t + ABTZ - 1 t. Med ABTZ = UTC+0100 blir begynnelsen lik UTC-tiden (som før).
    params['ABTZ'] er tidssonen i timer (standard 1).
    """
    from scipy.interpolate import griddata
    import numpy as np
    from datetime import timedelta

    nx_c = int(params['NX'])
    ny_c = int(params['NY'])
    x0 = params['XORIGKM'] * 1000.0
    y0 = params['YORIGKM'] * 1000.0
    dx = params['DGRIDKM'] * 1000.0

    cx = x0 + np.arange(nx_c) * dx + dx/2.0
    cy = y0 + np.arange(ny_c) * dx + dx/2.0
    cx, cy = np.meshgrid(cx, cy)

    nt = clouds.shape[0]
    
    with open(fn, 'w', encoding='ascii', newline='\n') as f:
        m_pts = (meps_x.flatten(), meps_y.flatten())
        
        for it in range(nt):
            # Begynnelsen av perioden i lokal standardtid (se docstring)
            dt = tm[it] + timedelta(hours=float(params.get('ABTZ', 1)) - 1.0)
            
            # Gjenopprettet V1.5.0 tidslogikk for å sikre Hour 1-24 format, ikke Hour 00.
            calmet_dt = dt - timedelta(days=1) if dt.hour == 0 else dt
            c_yr = calmet_dt.year
            c_jday = calmet_dt.timetuple().tm_yday
            c_hr = 24 if dt.hour == 0 else dt.hour
                
            calmet_date = int(f"{c_yr:04d}{c_jday:03d}{c_hr:02d}")
            
            # CALMET expects NO global file header for MCLOUD=2.
            # It expects "CLOUDFRA" followed by the time headers.
            # Using end time for both start and end as seen in legacy CLOUD.DAT
            f.write(f' "CLOUDFRA"   {calmet_date}           0   {calmet_date}        3600\n')
            
            cl_interp = griddata(m_pts, clouds[it].flatten(), (cx, cy), method='nearest')
            
            for j in range(ny_c):
                row_items = []
                for i in range(nx_c):
                    # Gridded skyfraksjon for CALMET MCLOUD=2 (skala 0.0 til 1.0)
                    cl_val = float(cl_interp[j, i])
                    if np.isnan(cl_val): cl_val = 0.0
                    cl_val = max(0.0, min(1.0, cl_val))
                    
                    row_items.append(f"{cl_val:10.5f}")
                    
                    if len(row_items) == 10:
                        line = " " + " ".join(row_items) + "\n"
                        f.write(line)
                        row_items = []
                
                if len(row_items) > 0:
                    line = " " + " ".join(row_items) + "\n"
                    f.write(line)

# Constants
RD = 287.058
RV = 461.5
EPS = RD / RV
G = 9.80665

def get_hybrid_coeffs(ds):
    for a_name in ['ap', 'ap_ml', 'ak', 'hyam', 'ap0', 'ap2']:
        if a_name in ds.variables or a_name in ds.coords:
            a = ds[a_name]
            for b_name in ['b', 'b_ml', 'bk', 'hybm', 'b0', 'b2']:
                if b_name in ds.variables or b_name in ds.coords:
                    b = ds[b_name]
                    return a, b
    return None, None

def calculate_pressure_ml(ds_sub, ap, b):
    p_s_var = next((v for v in ['surface_air_pressure', 'air_pressure_at_sea_level'] if v in ds_sub), None)
    if not p_s_var: return None
    p_surf = ds_sub[p_s_var].squeeze()
    if 'height0' in p_surf.dims: p_surf = p_surf.drop_vars('height0')
    p_ml = ap + b * p_surf
    return p_ml.transpose('time', 'hybrid', 'y', 'x').values

def calculate_height_ml_vec(p_ml, t_ml, q_ml, p_surf):
    nt, nh, ny, nx = p_ml.shape
    z_ml = np.zeros_like(p_ml); tv_ml = t_ml * (1 + 0.608 * q_ml)
    z_prev = np.zeros((nt, ny, nx)); p_prev = p_surf
    for k in range(nh - 1, -1, -1):
        pk, tvk = p_ml[:, k, :, :], tv_ml[:, k, :, :]
        dz = (RD * tvk / G) * np.log(np.maximum(p_prev, 1.0) / np.maximum(pk, 0.1))
        z_ml[:, k, :, :] = z_prev + dz / 2.0
        z_prev = z_prev + dz; p_prev = pk
    return z_ml

def calculate_rh(p_ml, t_ml, q_ml):
    e = p_ml * q_ml / (EPS + (1.0 - EPS) * q_ml)
    t_c = t_ml - 273.15
    esat = 611.2 * np.exp(17.67 * t_c / (t_c + 243.5))
    rh = 100.0 * e / esat
    return np.clip(rh, 0, 100)

def rotate_wind_to_utm(ds_sub, u_grid, v_grid, utm_zone):
    lon, lat = ds_sub.longitude.values, ds_sub.latitude.values
    
    # Standardverdier (fallback)
    lon_0, lat_0 = 15.0, 63.3
    
    # Dynamisk uttrekk fra filens metadata
    if 'projection_lambert' in ds_sub.variables:
        proj = ds_sub['projection_lambert']
        lon_0 = float(proj.attrs.get('longitude_of_central_meridian', lon_0))
        lat_0 = float(proj.attrs.get('latitude_of_projection_origin', lat_0))

    alpha_lcc = np.radians(lon - lon_0) * np.sin(np.radians(lat_0))
    lon_c = (int(utm_zone) - 1) * 6 - 180 + 3
    gamma_utm = np.radians(lon - lon_c) * np.sin(np.radians(lat))
    theta = alpha_lcc - gamma_utm
    
    while theta.ndim < u_grid.ndim:
        theta = np.expand_dims(theta, axis=0)
        
    u_utm = u_grid * np.cos(theta) - v_grid * np.sin(theta)
    v_utm = u_grid * np.sin(theta) + v_grid * np.cos(theta)
    return u_utm, v_utm

def interpolate_to_levels_vec(z_ml, data, target_levels, anchor_z=None, anchor_data=None):
    nt, nh, ny, nx = data.shape
    nz = len(target_levels)
    out = np.zeros((nt, nz, ny, nx))
    for j in range(ny):
        for i in range(nx):
            for t in range(nt):
                # Hybrid layers profile (bottom to top)
                h = z_ml[t, :, j, i][::-1]
                v = data[t, :, j, i][::-1]
                
                # Legg til forankringspunkt hvis oppgitt (f.eks. 10m vind eller 2m temp)
                if anchor_z is not None and anchor_data is not None:
                    h = np.insert(h, 0, anchor_z)
                    v = np.insert(v, 0, anchor_data[t, j, i])
                
                uh, uidx = np.unique(h, return_index=True)
                uv = v[uidx]
                
                if len(uh) > 1:
                    # Robust lineær interpolasjon (np.interp)
                    out[t, :, j, i] = np.interp(target_levels, uh, uv)
                else: 
                    out[t, :, j, i] = uv[0] if len(uv) > 0 else 0.0
    return out

def write_3dat_file_fixed(fn, ds_meta, lv, tm, u, v, u10, v10, t, t2m, rh, q, p, ps, pr, clouds, ceil, rad, cld, rain_mr, ice, snow, graupel, zone, x1_km, y1_km):
    nt, nz, ny, nx = u.shape
    lats, lons = ds_meta.latitude.values, ds_meta.longitude.values
    
    elev_var = next((v for v in ['surface_geopotential', 'geopotential'] if v in ds_meta), None)
    elev = ds_meta[elev_var].values.squeeze() / 9.81 if elev_var else np.zeros((ny,nx))
    lu_var = next((v for v in ['land_area_fraction', 'land_binary_mask'] if v in ds_meta), None)
    lu = np.where(ds_meta[lu_var].values.squeeze() < 0.5, 16, 18) if lu_var else np.ones((ny,nx)) * 18

    elev = np.nan_to_num(elev, nan=0.0)
    lu = np.nan_to_num(lu, nan=16)
    u = np.nan_to_num(u, nan=0.0)
    v = np.nan_to_num(v, nan=0.0)
    u10 = np.nan_to_num(u10, nan=0.0)
    v10 = np.nan_to_num(v10, nan=0.0)
    t = np.nan_to_num(t, nan=283.15)
    t2m = np.nan_to_num(t2m, nan=283.15)
    rh = np.nan_to_num(rh, nan=50.0)
    q = np.nan_to_num(q, nan=0.0)
    p = np.nan_to_num(p, nan=101325.0)
    ps = np.nan_to_num(ps, nan=101325.0)
    pr = np.nan_to_num(pr, nan=0.0)
    clouds = np.nan_to_num(clouds, nan=0.0)
    ceil = np.nan_to_num(ceil, nan=9999.0)
    rad = np.nan_to_num(rad, nan=0.0)
    cld = np.nan_to_num(cld, nan=0.0)
    rain_mr = np.nan_to_num(rain_mr, nan=0.0)
    ice = np.nan_to_num(ice, nan=0.0)
    snow = np.nan_to_num(snow, nan=0.0)
    graupel = np.nan_to_num(graupel, nan=0.0)

    with open(fn, 'w', encoding='ascii', newline='\n') as f:
        f.write(f"{'3D.DAT':<16}{'3.1':<16}{'Generated by CALMEPS V' + VERSION:<132}\n")
        f.write(f"{1:4d}\n")
        f.write(f"{'Generated by CALMEPS V' + VERSION:<132}\n")
        f.write(f"{0:3d}{1:3d}{1:3d}{1:3d}{1:3d}{0:3d}\n")

        
        maptxt = 'LCC '
        f.write(f"{maptxt:<4}{63.3:9.4f}{15.0:10.4f}{63.3:7.2f}{63.3:7.2f}{x1_km:10.3f}{y1_km:10.3f}{2.5:8.3f}{nx:4d}{ny:4d}{nz:3d}\n")
        flags = "".join([f"{0:3d}" for _ in range(30)])
        f.write(f"{flags}\n")
        
        dt0 = tm[0]
        f.write(f"{dt0.year:04d}{dt0.month:02d}{dt0.day:02d}{dt0.hour:02d}{0:04d}{nt:5d}{0:5d}{nx:4d}{ny:4d}{nz:4d}\n")
        latmin, latmax = float(np.min(lats)), float(np.max(lats))
        lonmin, lonmax = float(np.min(lons)), float(np.max(lons))
        
        f.write(f"{1:4d}{1:4d}{nx:4d}{ny:4d}{1:4d}{nz:4d}{lonmin:10.4f}{lonmax:10.4f}{latmin:9.4f}{latmax:9.4f}\n")
        
        for z_val in lv:
            sig = max(0.0, 1.0 - z_val / 10000.0) 
            f.write(f"{sig:6.3f}\n")
            
        for j in range(ny):
            for i in range(nx):
                la, lo = lats[j, i], lons[j, i]
                e = int(elev[j, i] if elev.ndim == 2 else (elev[0,j,i] if elev.ndim == 3 else elev))
                l = int(lu[j, i] if lu.ndim == 2 else (lu[0,j,i] if lu.ndim == 3 else lu))
                f.write(f"{i+1:4d}{j+1:4d}{la:9.4f}{lo:10.4f}{e:5d}{l:3d} {la:9.4f}{lo:10.4f}{e:5d}\n")

        for it in range(nt):
            dt = tm[it]
            for j in range(ny):
                for i in range(nx):
                    p_surf = np.clip(ps[it, j, i] / 100.0, 0.0, 9999.9)
                    rain = np.clip(pr[it, j, i] / 10.0, 0.0, 99.99)
                    
                    # Skydekke i tiendedeler (0-10)
                    cl_val = int(round(np.clip(clouds[it, j, i] * 10.0, 0, 10)))
                    ce_val = np.clip(ceil[it, j, i], 0.0, 9999.9)
                    rd_val = np.clip(rad[it, j, i], 0.0, 9999.9)
                    
                    temp_surf = np.clip(t2m[it, j, i], 150.0, 350.0)
                    q2 = np.clip(q[it, 0, j, i] * 1000.0, 0.0, 99.99)
                    
                    # Bruk direkte u10/v10 verdier
                    u10_val, v10_val = u10[it, j, i], v10[it, j, i]
                    ws10 = np.clip(np.sqrt(u10_val**2 + v10_val**2), 0.0, 99.9)
                    wd10 = (270 - np.degrees(np.arctan2(v10_val, u10_val))) % 360
                    
                    # Format 63 in CALMET.FOR version 3.0: i4,3i2,i4,i5,3i2,i4,i4,i3,f7.1,a5,i2,3f8.1,f8.2,2f8.1,a8
                    myrb, mmob, mdayb, mhrb = dt.year, dt.month, dt.day, dt.hour
                    myr, mmo, mday, mhr = myrb, mmob, mdayb, mhrb
                    ix, jx = i + 1, j + 1
                    crain_str = f"{rain:5.2f}"
                    f.write(f"{myrb:04d}{mmob:02d}{mdayb:02d}{mhrb:02d}{0:04d}{myr:05d}{mmo:02d}{mday:02d}{mhr:02d}{0:04d}{ix:04d}{jx:03d}{p_surf:7.1f}{crain_str:>5s}{cl_val:02d}{ce_val:8.1f}{rd_val:8.1f}{temp_surf:8.1f}{q2:8.2f}{wd10:8.1f}{ws10:8.1f}{'   0.000':>8s}\n")

                    for k in range(nz):
                        p_k = int(round(np.clip(p[it, k, j, i] / 100.0, 0, 9999)))
                        e_val = float(elev[j, i] if elev.ndim == 2 else (elev[0,j,i] if elev.ndim == 3 else elev))
                        z_k = int(round(lv[k] + e_val)) 
                        
                        t_k = np.clip(t[it, k, j, i], 150.0, 350.0)
                        u_k, v_k = u[it, k, j, i], v[it, k, j, i]
                        ws_k = np.clip(np.sqrt(u_k**2 + v_k**2), 0.0, 99.9)
                        wd_k = int(round((270 - np.degrees(np.arctan2(v_k, u_k))) % 360))
                        rh_k = int(round(np.clip(rh[it, k, j, i], 0.0, 100.0)))
                        vapmr = np.clip(q[it, k, j, i] * 1000.0, 0.0, 99.99)
                        
                        c_k = np.clip(cld[it, k, j, i] * 1000.0, 0.0, 99.999)
                        r_k = np.clip(rain_mr[it, k, j, i] * 1000.0, 0.0, 99.999)
                        i_k = np.clip(ice[it, k, j, i] * 1000.0, 0.0, 99.999)
                        s_k = np.clip(snow[it, k, j, i] * 1000.0, 0.0, 99.999)
                        g_k = np.clip(graupel[it, k, j, i] * 1000.0, 0.0, 99.999)
                        
                        f.write(f"{p_k:4d}{z_k:6d}{t_k:6.1f}{wd_k:4d}{ws_k:5.1f}{rh_k:3d}{vapmr:5.2f}{c_k:6.3f}{r_k:6.3f}{i_k:6.3f}{s_k:6.3f}{g_k:6.3f}\n")

# write_3dat_file_fixed bruker bare disse feltene fra ds_meta. Å laste hele
# datasettet (hundrevis av variabler i meps_det_2_5km) tok over 30 minutter per dag.
_META_VARS = ['surface_geopotential', 'geopotential', 'land_area_fraction', 'land_binary_mask']

def _load_meta(ds_sub):
    keep = [v for v in _META_VARS + ['latitude', 'longitude'] if v in ds_sub.data_vars]
    meta = ds_sub[keep]
    for c in ('latitude', 'longitude'):
        if c in ds_sub.coords and c not in meta.coords:
            meta = meta.assign_coords({c: ds_sub.coords[c]})
    return meta.isel(time=0, missing_dims='ignore').load()

# --- Sjekk av filen på THREDDS før åpning (HTTP-status) ---
_NET = {"ua": f"CALMEPS/{VERSION}", "log": None, "deadline": None}
DAY_BUDGET_S = 30 * 60  # standard tidsgrense per dag før dagen gis opp og fylles (gap-fill)


class DayTimeout(TimeoutError):
    """Tidsgrensen for dagen er nådd – dagen gis opp og fylles, kan hentes på nytt senere."""


def _deadline_passed(extra=0.0):
    dl = _NET.get("deadline")
    return bool(dl) and time.time() + extra > dl
_BUSY = (429, 500, 502, 503, 504)
_WAITS = (20, 60, 120, 240)


def _net_log(msg):
    fn = _NET.get("log")
    if fn:
        try:
            fn(msg)
        except Exception:
            pass


def probe_dap(url):
    """HTTP-status for <url>.das, eller None hvis serveren ikke svarte (tidsavbrudd o.l.)."""
    try:
        import requests
        r = requests.get(url + ".das", headers={"User-Agent": _NET["ua"]}, timeout=(15, 120))
        return r.status_code, r.headers.get("Retry-After")
    except Exception:
        return None, None


def check_dap(url, waits=_WAITS, sleep=time.sleep):
    """Sjekker at filen finnes før netCDF åpner den.

    netCDF-biblioteket gir bare «NetCDF: I/O failure» både når filen mangler (404) og når MET
    avviser eller struper forespørselen (429/503). Her skilles tilfellene: manglende filer hoppes
    over med en gang, og ved travel server ventes det og prøves på nytt. Svarer ikke serveren,
    prøver netCDF som før.
    """
    name = url.rsplit("/", 1)[-1]
    for i in range(len(waits) + 1):
        code, retry_after = probe_dap(url)
        if code is None or code == 200:
            return
        if code == 404:
            raise FileNotFoundError(f"{name} finnes ikke på THREDDS (HTTP 404)")
        if code in _BUSY and i < len(waits):
            wait = waits[i]
            try:
                wait = max(wait, min(300, int(retry_after)))
            except (TypeError, ValueError):
                pass
            if _deadline_passed(wait):
                raise DayTimeout(f"{name}: MET svarer travelt (HTTP {code}), og tidsgrensen for dagen er nådd")
            _net_log(f"  MET svarer travelt (HTTP {code}) for {name} – venter {wait} s og prøver igjen")
            sleep(wait)
            continue
        raise ConnectionError(f"THREDDS svarte HTTP {code} for {name}")


# Motor for OPeNDAP: netcdf4 (netCDF-C/libcurl) eller pydap (ren Python via requests).
# CALMEPS_ENGINE=pydap tvinger pydap. Ellers brukes netcdf4, og pydap tas i bruk resten av
# prosessen hvis netCDF-biblioteket ikke får åpnet en fil som HTTPS-sjekken fant.
_ENGINE = {"name": os.environ.get("CALMEPS_ENGINE", "netcdf4").strip().lower() or "netcdf4"}


def _with_retries(fn, max_retries=3):
    for attempt in range(max_retries):
        try:
            return fn()
        except Exception as e:
            if attempt < max_retries - 1 and not _deadline_passed():
                time.sleep(random.uniform(2.0, 5.0)) # Exponential backoff
            else:
                raise e


def pydap_available():
    try:
        import pydap.client  # noqa: F401
        return True
    except Exception:
        return False


def open_pydap(url):
    """Åpner med pydap (DAP2 over vanlig HTTPS, samme sertifikater som requests)."""
    import requests
    session = requests.Session()
    session.headers["User-Agent"] = _NET["ua"]
    last = None
    for u in (url, "dap2://" + url.split("://", 1)[1]):
        try:
            return xr.open_dataset(u, engine="pydap", session=session, chunks=None)
        except Exception as e:
            last = e
    raise last


# Hjelpefunksjon for å laste ned robust med fast netcdf4-motor
def open_met_dataset(url):
    check_dap(url)
    if _ENGINE["name"] == "pydap":
        return _with_retries(lambda: open_pydap(url))
    try:
        # uten dask (chunks=None). Med chunks={} ble hver variabel delt i
        # mange små OPeNDAP-forespørsler som gikk i parallell og ga «DAP failure».
        return _with_retries(lambda: xr.open_dataset(url, engine='netcdf4', chunks=None))
    except OSError as e:
        if not pydap_available():
            raise
        name = url.rsplit("/", 1)[-1]
        ds = _with_retries(lambda: open_pydap(url))
        _ENGINE["name"] = "pydap"
        _net_log(f"  netCDF-biblioteket fikk ikke åpnet {name} ({e}). "
                 "Bruker pydap (vanlig HTTPS) for resten av uttrekket.")
        return ds

# --- Nettverksoppsett for OPeNDAP (netCDF-C/libcurl) ---
def _rc_set(key, value):
    try:
        import netCDF4
        fn = getattr(netCDF4, "rc_set", None)
        if fn is not None:
            fn(key, str(value))
    except Exception:
        pass


def setup_dods_conf(out_dir, email):
    """Identifikasjon, tidsavbrudd, sertifikater og proxy for netCDF-Cs libcurl.

    netCDF-C leser ikke DODS_CONF, men .dodsrc i hjemmemappen eller arbeidsmappen. Derfor settes
    verdiene også direkte med netCDF4.rc_set. libcurl bruker bare proxy fra miljøvariabler, så en
    proxy satt i operativsystemet (Windows/macOS) kopieres dit.
    """
    ua = f"CALMEPS/{VERSION} ({email})"
    _NET["ua"] = ua
    conf_path = os.path.join(out_dir, ".dodsrc")
    try:
        with open(conf_path, "w") as f:
            f.write(f"HTTP.USERAGENT={ua}\n")
            f.write("HTTP.TIMEOUT=600\n")
            f.write("HTTP.CONNECTTIMEOUT=60\n")
        os.environ["DODS_CONF"] = conf_path
    except OSError:
        pass
    _rc_set("HTTP.USERAGENT", ua)
    _rc_set("HTTP.TIMEOUT", 600)
    _rc_set("HTTP.CONNECTTIMEOUT", 60)
    try:
        import certifi
        ca = os.environ.get("SSL_CERT_FILE") or os.environ.get("CURL_CA_BUNDLE") or certifi.where()
        if os.path.exists(ca):
            _rc_set("HTTP.SSL.CAINFO", ca)
    except Exception:
        pass
    try:
        if not any(os.environ.get(k) for k in ("https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY")):
            import urllib.request
            proxy = urllib.request.getproxies().get("https")
            if proxy:
                os.environ["https_proxy"] = proxy
                _rc_set("HTTP.PROXY.SERVER", proxy)
    except Exception:
        pass


def _short_err(e):
    msg = f"{type(e).__name__}: {e}"
    return msg if len(msg) < 300 else msg[:300] + " …"


def worker_process(chunk_data, p_name, zone, cx, cy, out_dir, domain_size, user_email, q_out, grid_params=None,
                   cache_dir=None, day_budget_s=DAY_BUDGET_S, refetch=None):
    """Henter én måned og skriver 3D.DAT (+ CLOUD.DAT).

    cache_dir: hurtiglager for gjenopptak (se resume.py). Dager som finnes der, leses derfra,
    unntatt dager i «refetch» (ÅÅÅÅMMDD), som hentes på nytt.
    day_budget_s: hvor lenge vi prøver én dag før den gis opp og fylles (gap-fill).
    """
    from . import resume as R
    month_dates, chunk_idx = chunk_data[0], chunk_data[1]
    refetch = set(refetch or ())
    try:
        setup_dods_conf(out_dir, user_email)
        # Anti-DDoS forsinkelse for flerkjerne-start
        time.sleep(random.uniform(1.0, 10.0)) 

        start_m = month_dates[0].strftime('%Y%m%d')
        end_m = month_dates[-1].strftime('%Y%m%d')
        base_name = f"MEPS_{start_m}-{end_m}_{p_name}_{chunk_idx:02d}"
        log_file = os.path.join(out_dir, f"{base_name}.log")
        
        def log_local(msg):
            with open(log_file, "a") as f: f.write(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}\n")
            if q_out: q_out.put(('log', msg))
        _NET["log"] = log_local
        
        log_local(f"Process started for chunk {chunk_idx}: {start_m} to {end_m}")
        
        z_target = [10, 30, 60, 120, 240, 480, 920, 1600, 2500, 3500, 5000, 7000]
        # Legg til buffer for å sikre full dekning (f.eks. +4 celler gir 5km ekstra på hver side)
        nx_ext = int(domain_size / 2.5) + 4
        ny_ext = int(domain_size / 2.5) + 4
        
        collected_data, ds_meta = [], None
        ix, iy = None, None
        x1_km, y1_km = 0.0, 0.0
        qa_node_info = None # (lat, lon, utmx, utmy, rel_y, rel_x)
        utm_coords_sub = None
        _gs = R.load_grid(cache_dir)
        if _gs:
            ix, iy, x1_km, y1_km = _gs["ix"], _gs["iy"], _gs["x1_km"], _gs["y1_km"]
            qa_node_info, utm_coords_sub, ds_meta = _gs["qa_node_info"], _gs["utm_coords_sub"], _gs["ds_meta"]
        n_cached = 0
        
        for curr in month_dates:
            dt_str = curr.strftime('%Y%m%d')
            if dt_str not in refetch and ds_meta is not None:
                _pk = R.load_day(cache_dir, curr)
                if _pk is not None:
                    collected_data.append(_pk)
                    n_cached += 1
                    if q_out: q_out.put(('progress', 1))
                    continue
            # Hvil før neste fil
            time.sleep(random.uniform(1.0, 2.0)) 
            _NET["deadline"] = (time.time() + float(day_budget_s)) if day_budget_s else None

            base = f"https://thredds.met.no/thredds/dodsC/meps25epsarchive/{curr.year}/{curr.month:02d}/{curr.day:02d}/"
            
            sources = []
            for ext in ['.ncml', '.nc']:
                sources.append((f"meps_det_2_5km_{dt_str}T00Z{ext}", None))
                sources.append((f"meps_det_ml_{dt_str}T00Z{ext}", f"meps_det_sfc_{dt_str}T00Z{ext}"))
                sources.append((f"meps_lagged_6_h_vc_2_5km_{dt_str}T00Z{ext}", f"meps_det_sfc_{dt_str}T00Z{ext}"))
                sources.append((f"meps_subset_2_5km_{dt_str}T00Z{ext}", None))
            
            found = False
            open_errors = {}
            for ml_fn, sfc_fn in sources:
                if _deadline_passed():
                    open_errors["(tidsgrense)"] = (f"ga opp etter {float(day_budget_s) / 60:g} min – "
                                                   "dagen kan hentes på nytt senere")
                    break
                try:
                    ds = open_met_dataset(base + ml_fn)
                    log_local(f"  Åpnet {ml_fn}")
                    if sfc_fn:
                        try:
                            ds_sfc = open_met_dataset(base + sfc_fn)
                            common_coords = set(ds.coords) & set(ds_sfc.coords)
                            ds = xr.merge([ds, ds_sfc.drop_vars(common_coords)], compat='override')
                        except: pass
                    
                    # Plan B: Håndter ensemble-medlemmer hvis kontrollkjøring mangler
                    n_members = ds.sizes.get('ensemble_member', 1)
                    member_found = False
                    
                    for m_idx in range(n_members):
                        try:
                            if 'ensemble_member' in ds.sizes:
                                ds_mem = ds.isel(ensemble_member=m_idx, drop=True)
                            else:
                                ds_mem = ds
                            
                            for d in ['height0', 'height1', 'height2', 'height3', 'nvcross', 'two']:
                                if d in ds_mem.sizes: ds_mem = ds_mem.isel({d: 0}, drop=True) if ds_mem.sizes[d] > 1 else ds_mem.squeeze(d, drop=True)
                            
                            if ix is None:
                                lat_grid = ds_mem.latitude.values
                                lon_grid = ds_mem.longitude.values
                                transformer_to_utm = Transformer.from_crs("epsg:4326", f"epsg:326{zone}", always_xy=True)
                                utm_x_grid, utm_y_grid = transformer_to_utm.transform(lon_grid, lat_grid)
                                dist_sq_node = (utm_x_grid - cx)**2 + (utm_y_grid - cy)**2
                                
                                # Finn det absolutte nærmeste punktet i MEPS-gridet for QA
                                iy_closest, ix_closest = np.unravel_index(np.argmin(dist_sq_node), dist_sq_node.shape)
                                
                                # Bestem startpunkt for CALMET-blokken (ix, iy)
                                best_dist = float('inf')
                                for j in range(max(0, iy_closest - 15), min(ds_mem.y.size - ny_ext, iy_closest + 15)):
                                    for i in range(max(0, ix_closest - 15), min(ds_mem.x.size - nx_ext, ix_closest + 15)):
                                        block_center_x = np.mean(utm_x_grid[j:j+ny_ext, i:i+nx_ext])
                                        block_center_y = np.mean(utm_y_grid[j:j+ny_ext, i:i+nx_ext])
                                        dist = (block_center_x - cx)**2 + (block_center_y - cy)**2
                                        if dist < best_dist:
                                            best_dist = dist
                                            ix = i
                                            iy = j
                                
                                x1_km = float(ds_mem.x[ix].item() if ds_mem.x.max().item() < 50000 else ds_mem.x[ix].item() / 1000.0)
                                y1_km = float(ds_mem.y[iy].item() if ds_mem.y.max().item() < 50000 else ds_mem.y[iy].item() / 1000.0)
                                
                                # Lagre QA-metadata (relativt til blokken vi trekker ut)
                                qa_node_info = (
                                    float(ds_mem.latitude.values[iy_closest, ix_closest]),
                                    float(ds_mem.longitude.values[iy_closest, ix_closest]),
                                    float(utm_x_grid[iy_closest, ix_closest]),
                                    float(utm_y_grid[iy_closest, ix_closest]),
                                    iy_closest - iy, # rel_y
                                    ix_closest - ix # rel_x
                                )
                                
                            ds_sub = ds_mem.isel(x=slice(ix, ix+nx_ext), y=slice(iy, iy+ny_ext), time=slice(0, 24))
                            if utm_coords_sub is None:
                                utm_coords_sub = (utm_x_grid[iy:iy+ny_ext, ix:ix+nx_ext], utm_y_grid[iy:iy+ny_ext, ix:ix+nx_ext])

                            # --- SIKKERHETSMEKANISME: INTERPOLERING AV LAV OPPLØSNING ---
                            if 1 < ds_sub.time.size < 24:
                                current_res = (pd.to_datetime(ds_sub.time.values[1]) - pd.to_datetime(ds_sub.time.values[0])).total_seconds() / 3600
                                log_local(f"  [ADVARSEL] Lav tidsoppløsning detektert ({current_res:.0f}t). Interpolerer til 1t...")

                                # Opprett mål-tidsstempler (24 timer fra start-dato)
                                target_times = pd.date_range(start=curr, periods=24, freq='H')

                                # Interpoler hele datasettet lineært
                                ds_sub = ds_sub.interp(time=target_times, method='linear', kwargs={'fill_value': 'extrapolate'})
                                log_local(f"  [OK] Interpolering ferdig. Ny størrelse: {ds_sub.time.size} steg.")

                            if ds_sub.time.size < 24:
                                continue
                            # ---------------------------------------------------------
                            t_v = ds_sub.air_temperature_ml.load().transpose('time', 'hybrid', 'y', 'x').values
                            q_v = ds_sub.specific_humidity_ml.load().transpose('time', 'hybrid', 'y', 'x').values
                            u_v = ds_sub.x_wind_ml.load().transpose('time', 'hybrid', 'y', 'x').values
                            v_v = ds_sub.y_wind_ml.load().transpose('time', 'hybrid', 'y', 'x').values
                            
                            # Håndtering av 2m temperatur
                            t2m_var = next((v for v in ['air_temperature_2m'] if v in ds_sub), None)
                            if t2m_var:
                                t2m_v = ds_sub[t2m_var].load().squeeze().values
                                if t2m_v.ndim == 2: t2m_v = t2m_v[None, :, :]
                            else:
                                t2m_v = t_v[:, -1, :, :] 

                            # Håndtering av overflatevind
                            u10_var = next((v for v in ['x_wind_10m'] if v in ds_sub), None)
                            v10_var = next((v for v in ['y_wind_10m'] if v in ds_sub), None)
                            if u10_var and v10_var:
                                u10_v = ds_sub[u10_var].load().squeeze().values
                                v10_v = ds_sub[v10_var].load().squeeze().values
                                if u10_v.ndim == 2: u10_v = u10_v[None, :, :]
                                if v10_v.ndim == 2: v10_v = v10_v[None, :, :]
                            else:
                                u10_v = u_v[:, -1, :, :]
                                v10_v = v_v[:, -1, :, :]

                            cld_var = next((v for v in ['mass_fraction_of_cloud_liquid_water_in_air_ml', 'specific_cloud_liquid_water_content_ml'] if v in ds_sub), None)
                            cld_v = ds_sub[cld_var].load().transpose('time', 'hybrid', 'y', 'x').values if cld_var else np.zeros_like(t_v)
                            
                            # Snødekke på bakken for dynamisk GEO.DAT
                            sfc_snow_var = next((v for v in ['SFX_H_SNOW', 'surface_snow_thickness', 'liquid_water_content_of_surface_snow', 'surface_snow_amount'] if v in ds_sub), None)
                            sfc_snow_v = ds_sub[sfc_snow_var].load().squeeze().values if sfc_snow_var else np.zeros_like(t2m_v)
                            if sfc_snow_v.ndim == 2: sfc_snow_v = sfc_snow_v[None, :, :]

                            rain_var = next((v for v in ['mass_fraction_of_rain_in_air_ml', 'specific_rain_water_content_ml'] if v in ds_sub), None)
                            rain_v = ds_sub[rain_var].load().transpose('time', 'hybrid', 'y', 'x').values if rain_var else np.zeros_like(t_v)

                            ice_var = next((v for v in ['mass_fraction_of_cloud_ice_in_air_ml', 'specific_cloud_ice_content_ml'] if v in ds_sub), None)
                            ice_v = ds_sub[ice_var].load().transpose('time', 'hybrid', 'y', 'x').values if ice_var else np.zeros_like(t_v)

                            snow_var = next((v for v in ['mass_fraction_of_snow_in_air_ml', 'specific_snow_water_content_ml'] if v in ds_sub), None)
                            snow_v = ds_sub[snow_var].load().transpose('time', 'hybrid', 'y', 'x').values if snow_var else np.zeros_like(t_v)

                            graupel_var = next((v for v in ['mass_fraction_of_graupel_in_air_ml', 'specific_graupel_water_content_ml'] if v in ds_sub), None)
                            graupel_v = ds_sub[graupel_var].load().transpose('time', 'hybrid', 'y', 'x').values if graupel_var else np.zeros_like(t_v)
                            
                            # --- SKYER OG STRÅLING (V1.4.6/7) ---
                            cct_var = next((v for v in ['cloud_area_fraction', 'total_cloud_cover', 'cloud_fraction'] if v in ds_sub), None)
                            if cct_var:
                                cct_v = ds_sub[cct_var].load().squeeze().values
                            else:
                                cct_v = np.zeros_like(t2m_v)
                                log_local(f"    - [SYSTEM] {dt_str}: Ingen skydekke-variabel funnet. Setter 0.0.")
                            if cct_v.ndim == 2: cct_v = cct_v[None, :, :]

                            # Takhøyde (Ceiling Height)
                            ceil_var = next((v for v in ['cloud_base_altitude', 'cloud_base_height'] if v in ds_sub), None)
                            if ceil_var:
                                ceil_v = ds_sub[ceil_var].load().squeeze().values
                                if ceil_v.ndim == 2: ceil_v = ceil_v[None, :, :]
                            else:
                                # Plan B Fallback for takhøyde
                                ceil_v = np.where(cct_v > 0.4, 2000.0, 9999.0)
                                log_local(f"    - [FALLBACK] PLAN B AKTIVERT {dt_str}: Bruker meteorologisk estimat for takhøyde.")

                            # Solinnstråling
                            rad_var = next((v for v in ['surface_downwelling_shortwave_flux_in_air', 'surface_solar_radiation_downwards', 'integral_of_surface_net_downward_shortwave_flux_acc'] if v in ds_sub), None)
                            if rad_var:
                                rad_v = ds_sub[rad_var].load().squeeze().values
                                if rad_v.ndim == 2: rad_v = rad_v[None, :, :]
                            else:
                                rad_v = np.zeros_like(t2m_v)
                                log_local(f"    - [INFO] {dt_str}: Ingen strålingsvariabel funnet i kilden. Satt til 0.0.")

                            p_s_var = next((v for v in ['surface_air_pressure', 'air_pressure_at_sea_level'] if v in ds_sub), None)
                            p_s = ds_sub[p_s_var].load().values.reshape(ds_sub.time.size, ds_sub.y.size, ds_sub.x.size)
                            
                            prec_var = next((vn for vn in ['precipitation_amount_acc', 'precipitation_amount', 'total_precipitation'] if vn in ds_sub), None)
                            pr_a = ds_sub[prec_var].load().squeeze().values if prec_var else np.zeros_like(p_s)
                            if pr_a.ndim == 2: pr_a = pr_a[None,:,:]
                            
                            # --- Robusthet (V1.4.9): Fjern NaN før videre beregning og QA-uttrekk ---
                            # Solinnstråling (V1.4.10)
                            rad_var = next((v for v in ['surface_downwelling_shortwave_flux_in_air', 'surface_solar_radiation_downwards', 'integral_of_surface_net_downward_shortwave_flux_acc'] if v in ds_sub), None)
                            if rad_var:
                                rad_v = ds_sub[rad_var].load().squeeze().values
                                if rad_v.ndim == 2: rad_v = rad_v[None, :, :]
                            else:
                                rad_v = np.zeros_like(t2m_v)

                            t_v = np.nan_to_num(t_v, nan=283.15)
                            q_v = np.nan_to_num(q_v, nan=0.0)
                            u_v = np.nan_to_num(u_v, nan=0.0)
                            v_v = np.nan_to_num(v_v, nan=0.0)
                            t2m_v = np.nan_to_num(t2m_v, nan=283.15)
                            u10_v = np.nan_to_num(u10_v, nan=0.0)
                            v10_v = np.nan_to_num(v10_v, nan=0.0)
                            cct_v = np.nan_to_num(cct_v, nan=0.0)
                            ceil_v = np.nan_to_num(ceil_v, nan=9999.0)
                            rad_v = np.nan_to_num(rad_v, nan=0.0)
                            p_s = np.nan_to_num(p_s, nan=101325.0)
                            pr_a = np.nan_to_num(pr_a, nan=0.0)
                            cld_v = np.nan_to_num(cld_v, nan=0.0)
                            rain_v = np.nan_to_num(rain_v, nan=0.0)
                            ice_v = np.nan_to_num(ice_v, nan=0.0)
                            snow_v = np.nan_to_num(snow_v, nan=0.0)
                            graupel_v = np.nan_to_num(graupel_v, nan=0.0)
                            sfc_snow_v = np.nan_to_num(sfc_snow_v, nan=0.0)
                            
                            ap, b = get_hybrid_coeffs(ds_mem)
                            if ap is None: continue
                            
                            p_ml = calculate_pressure_ml(ds_sub, ap, b)
                            z_ml = calculate_height_ml_vec(p_ml, t_v, q_v, p_s[:p_ml.shape[0]])
                            rh_ml = calculate_rh(p_ml, t_v, q_v)
                            u_t, v_t = rotate_wind_to_utm(ds_sub, u_v, v_v, zone)
                            u10_t, v10_t = rotate_wind_to_utm(ds_sub, u10_v, v10_v, zone)
                            
                            strict_times = pd.to_datetime([curr + timedelta(hours=h) for h in range(24)])
                            
                            packet = {
                                'u': interpolate_to_levels_vec(z_ml, u_t, z_target, anchor_z=10.0, anchor_data=u10_t), 
                                'v': interpolate_to_levels_vec(z_ml, v_t, z_target, anchor_z=10.0, anchor_data=v10_t),
                                'u10': u10_t[:p_ml.shape[0]],
                                'v10': v10_t[:p_ml.shape[0]],
                                't': interpolate_to_levels_vec(z_ml, t_v, z_target, anchor_z=2.0, anchor_data=t2m_v), 
                                't2m': t2m_v[:p_ml.shape[0]],
                                'rh': interpolate_to_levels_vec(z_ml, rh_ml, z_target),
                                'q': interpolate_to_levels_vec(z_ml, q_v, z_target),
                                'p': interpolate_to_levels_vec(z_ml, p_ml, z_target), 
                                'cld': interpolate_to_levels_vec(z_ml, cld_v, z_target),
                                'rain_mr': interpolate_to_levels_vec(z_ml, rain_v, z_target),
                                'ice': interpolate_to_levels_vec(z_ml, ice_v, z_target),
                                'snow': interpolate_to_levels_vec(z_ml, snow_v, z_target),
                                'graupel': interpolate_to_levels_vec(z_ml, graupel_v, z_target),
                                'ps': p_s[:p_ml.shape[0]], 
                                'pr_acc': pr_a[:p_ml.shape[0]],
                                'clouds': cct_v[:p_ml.shape[0]],
                                'sfc_snow': sfc_snow_v[:p_ml.shape[0]],
                                'ceil': ceil_v[:p_ml.shape[0]],
                                'rad': rad_v[:p_ml.shape[0]],
                                'times': strict_times, 'found': True, 'orig_date': curr
                            }
                            collected_data.append(packet)
                            if ds_meta is None:
                                ds_meta = _load_meta(ds_sub)
                                R.save_grid(cache_dir, {"ix": ix, "iy": iy, "x1_km": x1_km, "y1_km": y1_km,
                                                        "qa_node_info": qa_node_info,
                                                        "utm_coords_sub": utm_coords_sub, "ds_meta": ds_meta})
                            try:
                                R.save_day(cache_dir, curr, packet)
                            except Exception as _ce:  # noqa: BLE001
                                log_local(f"  (kunne ikke lagre {dt_str} i hurtiglageret: {_ce})")
                            
                            msg = f"  OK {dt_str} [Member: {m_idx}]"
                            if m_idx > 0:
                                msg = f"  OK {dt_str} [Plan B: Bruker Ensemble-medlem {m_idx}]"
                            
                            log_local(msg)
                            if q_out: q_out.put(('progress', 1))
                            member_found = True
                            break
                        except Exception as _e:  # logg i stedet for å tie
                            log_local(f"  Hopper over {ml_fn} medlem {m_idx}: {type(_e).__name__}: {_e}")
                            continue
                    
                    if member_found:
                        ds.close(); found = True; break
                    else:
                        ds.close()
                except Exception as _e:
                    open_errors[ml_fn] = _short_err(_e)
                    continue
                
            _NET["deadline"] = None
            if not found:
                log_local(f"  [MISSING DATA] {dt_str} - Marked for gap-fill")
                # vis hvorfor (ulike feilmeldinger fra forsøkene på å åpne filene)
                for _msg in list(dict.fromkeys(open_errors.values()))[:3]:
                    _fns = [k for k, v in open_errors.items() if v == _msg]
                    log_local(f"    {len(_fns)} fil(er), f.eks. {_fns[0]}: {_msg}")
                collected_data.append({'found': False, 'orig_date': curr})
                if q_out: q_out.put(('progress', 1))
        
        if n_cached:
            log_local(f"  {n_cached} dag(er) i {start_m[:6]} lest fra hurtiglageret (hentet i en tidligere kjøring)")
        global_fallback = next((p for p in collected_data if p['found']), None)
        if global_fallback is None: return f"File chunk {chunk_idx} failed."
        
        last_valid = global_fallback; gaps_filled = 0
        final_u, final_v, final_u10, final_v10 = [], [], [], []
        final_t, final_t2m, final_rh, final_q, final_p, final_ps, final_prec, final_times = [], [], [], [], [], [], [], []
        final_cld, final_rain_mr, final_ice, final_snow, final_graupel, final_clouds, final_ceil, final_rad = [], [], [], [], [], [], [], []
        final_sfc_snow = []
        
        # QA extraction series
        qa_series = []
        qy, qx = qa_node_info[4], qa_node_info[5]
        
        for p in collected_data:
            if p['found']: current = p; last_valid = p
            else:
                gaps_filled += 1
                log_local(f"  [Plan C: GAP-FILL] {p['orig_date'].strftime('%Y-%m-%d')} mangler. Fyller med data inkl. skyer fra {last_valid['orig_date'].strftime('%Y-%m-%d')}")
                current = last_valid.copy(); current['times'] = pd.to_datetime([p['orig_date'] + timedelta(hours=h) for h in range(24)])
            
            final_u.append(current['u']); final_v.append(current['v'])
            final_u10.append(current['u10']); final_v10.append(current['v10'])
            final_t.append(current['t']); final_t2m.append(current['t2m'])
            final_rh.append(current['rh']); final_q.append(current['q']); final_p.append(current['p']); final_ps.append(current['ps'])
            final_cld.append(current['cld']); final_rain_mr.append(current['rain_mr']); final_ice.append(current['ice']); final_snow.append(current['snow']); final_graupel.append(current['graupel'])
            final_clouds.append(current['clouds']); final_ceil.append(current['ceil']); final_rad.append(current['rad'])
            final_sfc_snow.append(current.get('sfc_snow', np.zeros_like(current['t2m'])))
            
            acc = current['pr_acc']; pr_hourly = np.zeros_like(acc)
            if p['found'] and acc.shape[0] > 1: pr_hourly[1:] = np.diff(acc, axis=0)
            pr_hourly = np.maximum(pr_hourly, 0.0)
            final_prec.append(pr_hourly); final_times.extend(current['times'])
            
            # QA Data extraction for this chunk
            for it in range(len(current['times'])):
                u10q, v10q = current['u10'][it, qy, qx], current['v10'][it, qy, qx]
                ws10q = np.sqrt(u10q**2 + v10q**2)
                wd10q = (270 - np.degrees(np.arctan2(v10q, u10q))) % 360
                
                # Nytt i V1.4.7: Utvidet QA data
                cl_10 = int(round(np.clip(current['clouds'][it, qy, qx] * 10.0, 0, 10)))
                pg_val = calculate_pg_class(ws10q, cl_10, current['times'][it], qa_node_info[0], qa_node_info[1])
                ceil_val = float(np.nan_to_num(current['ceil'][it, qy, qx], nan=9999.0))
                
                qa_series.append({
                    'Timestamp': current['times'][it],
                    'Temp_2m_C': current['t2m'][it, qy, qx] - 273.15,
                    'Wind_Speed_10m_ms': ws10q,
                    'Wind_Dir_10m_deg': wd10q,
                    'Precip_mm_h': pr_hourly[it, qy, qx], # Rettet: Bruker nå hourly diff
                    'Cloud_Cover_10th': cl_10,
                    'Ceiling_m': ceil_val,
                    'PG_Stability_Class': pg_val
                })
            
        fpath = os.path.join(out_dir, f"{base_name}_3D.DAT")
        # cpath = os.path.join(out_dir, f"{base_name}_CLOUD.DAT") # V1.4.7b: Deaktivert for grid-fleksibilitet
        
        # Beregn månedlig (eller chunk) snitt for snødekke
        chunk_sfc_snow = np.concatenate(final_sfc_snow)
        avg_sfc_snow = np.mean(chunk_sfc_snow, axis=0) # (ny, nx)
        snow_map = (avg_sfc_snow > 0.01).astype(int) # Terskel: 1 cm / 10mm SWE
        snow_map_path = os.path.join(out_dir, f"{base_name}_snowmap.npy")
        np.save(snow_map_path, snow_map)
        # lagre MEPS-cellenes UTM-koordinater slik at snøkartet kan legges på CALMET-gitteret
        try:
            np.savez(snow_map_path.replace(".npy", "_grid.npz"), snow=snow_map,
                     x=np.asarray(utm_coords_sub[0], dtype=float), y=np.asarray(utm_coords_sub[1], dtype=float),
                     zone=int(zone))
        except Exception as e:
            log_local(f"Kunne ikke lagre koordinater for snøkartet: {e}")
        
        # Lagre også som en lesbar tekstfil for brukeren
        txt_path = snow_map_path.replace(".npy", ".txt")
        np.savetxt(txt_path, snow_map, fmt='%d')
        
        log_local(f"Genererte snøkart for dynamisk GEO.DAT: {snow_map_path} (og {txt_path})")
        
        log_local(f"Genererer 3D.DAT: {fpath}")
        write_3dat_file_fixed(fpath, ds_meta, z_target, final_times, 
                              np.concatenate(final_u), np.concatenate(final_v), 
                              np.concatenate(final_u10), np.concatenate(final_v10),
                              np.concatenate(final_t), np.concatenate(final_t2m),
                              np.concatenate(final_rh), np.concatenate(final_q), 
                              np.concatenate(final_p), np.concatenate(final_ps), 
                              np.concatenate(final_prec), 
                              np.concatenate(final_clouds),
                              np.concatenate(final_ceil),
                              np.concatenate(final_rad),
                              np.concatenate(final_cld), np.concatenate(final_rain_mr),
                              np.concatenate(final_ice), np.concatenate(final_snow),
                              np.concatenate(final_graupel),
                              zone, x1_km, y1_km)
                              
        # Gridded CLOUD.DAT på CALMET-gitteret (grid_params: NX, NY, XORIGKM, YORIGKM, DGRIDKM, IUTMZN)
        if grid_params:
            try:
                params = {
                    'NX': int(grid_params['NX']),
                    'NY': int(grid_params['NY']),
                    'XORIGKM': float(grid_params['XORIGKM']),
                    'YORIGKM': float(grid_params['YORIGKM']),
                    'DGRIDKM': float(grid_params['DGRIDKM']),
                    'IUTMZN': int(grid_params.get('IUTMZN', zone)),
                    'ABTZ': float(grid_params.get('ABTZ', 1)),
                }
                cpath = os.path.join(out_dir, f"{base_name}_CLOUD.DAT")
                log_local(f"Genererer gridded CLOUD.DAT for {params['NX']}x{params['NY']} domene: {cpath}")
                write_clouddat_file_interp(
                    cpath, final_times, 
                    np.concatenate(final_clouds), np.concatenate(final_ceil),
                    utm_coords_sub[0], utm_coords_sub[1], params
                )
            except Exception as e:
                log_local(f"Feil under generering av CLOUD.DAT: {e}")
        
        gap_days = [p['orig_date'].strftime('%Y%m%d') for p in collected_data if not p['found']]
        if cache_dir:
            try:
                R.save_qa(cache_dir, month_dates, qa_series, qa_node_info)
                R.write_status(cache_dir, month_dates, fpath, gap_days)
                if not gap_days:  # ferdig uten hull: dagene trengs ikke lenger
                    R.drop_days(cache_dir, month_dates)
            except Exception as _se:  # noqa: BLE001
                log_local(f"  (kunne ikke skrive status for gjenopptak: {_se})")
        if q_out: q_out.put(('qa_data', (qa_series, qa_node_info)))
        return f"File {base_name}_3D.DAT complete{(' (Gap-filled: ' + ', '.join(gap_days) + ')' if gaps_filled > 0 else '')}."
    except Exception as e: return f"Process chunk {chunk_idx} crashed: {e}"

def worker_process_forecast(p_name, zone, cx, cy, out_dir, domain_size, user_email, q_out):
    try:
        setup_dods_conf(out_dir, user_email)
        log_file = os.path.join(out_dir, f"{p_name}_PROGNOSE.log")
        def log_local(msg):
            with open(log_file, "a") as f: f.write(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}\n")
            if q_out: q_out.put(('log', msg))
        _NET["log"] = log_local
            
        log_local("Starter søk etter nyeste varsel på THREDDS...")
        
        z_target = [10, 30, 60, 120, 240, 480, 920, 1600, 2500, 3500, 5000, 7000]
        # Legg til buffer for å sikre full dekning (f.eks. +4 celler gir 5km ekstra på hver side)
        nx_ext = int(domain_size / 2.5) + 4
        ny_ext = int(domain_size / 2.5) + 4
        
        ix, iy = None, None
        x1_km, y1_km = 0.0, 0.0
        ds_meta = None
        packet = None
        qa_node_info = None
        
        now = datetime.utcnow()
        candidates = []
        for d in [0, 1]:
            for h in [18, 12, 6, 0]:
                candidates.append(now.replace(hour=h, minute=0, second=0, microsecond=0) - timedelta(days=d))
        
        for cand in candidates:
            dt_str = cand.strftime('%Y%m%d')
            hh_str = cand.strftime('%H')
            base = f"https://thredds.met.no/thredds/dodsC/meps25epsarchive/{cand.year}/{cand.month:02d}/{cand.day:02d}/"
            
            sources = []
            for ext in ['.ncml', '.nc']:
                sources.append((f"meps_det_2_5km_{dt_str}T{hh_str}Z{ext}", None))
                sources.append((f"meps_det_ml_{dt_str}T{hh_str}Z{ext}", f"meps_det_sfc_{dt_str}T{hh_str}Z{ext}"))
            
            found = False
            for ml_fn, sfc_fn in sources:
                try:
                    ds = open_met_dataset(base + ml_fn)
                    if sfc_fn:
                        try:
                            ds_sfc = open_met_dataset(base + sfc_fn)
                            common_coords = set(ds.coords) & set(ds_sfc.coords)
                            ds = xr.merge([ds, ds_sfc.drop_vars(common_coords)], compat='override')
                        except: pass
                    
                    n_members = ds.sizes.get('ensemble_member', 1)
                    for m_idx in range(n_members):
                        try:
                            if 'ensemble_member' in ds.sizes:
                                ds_mem = ds.isel(ensemble_member=m_idx, drop=True)
                            else:
                                ds_mem = ds
                                
                            for d in ['height0', 'height1', 'height2', 'height3', 'nvcross', 'two']:
                                if d in ds_mem.sizes: ds_mem = ds_mem.isel({d: 0}, drop=True) if ds_mem.sizes[d] > 1 else ds_mem.squeeze(d, drop=True)
                            
                            if ix is None:
                                lat_grid = ds_mem.latitude.values
                                lon_grid = ds_mem.longitude.values
                                transformer_to_utm = Transformer.from_crs("epsg:4326", f"epsg:326{zone}", always_xy=True)
                                utm_x_grid, utm_y_grid = transformer_to_utm.transform(lon_grid, lat_grid)
                                dist_sq_node = (utm_x_grid - cx)**2 + (utm_y_grid - cy)**2
                                iy_closest, ix_closest = np.unravel_index(np.argmin(dist_sq_node), dist_sq_node.shape)
                                
                                best_dist = float('inf')
                                for j in range(max(0, iy_closest - 15), min(ds_mem.y.size - ny_ext, iy_closest + 15)):
                                    for i in range(max(0, ix_closest - 15), min(ds_mem.x.size - nx_ext, ix_closest + 15)):
                                        block_center_x = np.mean(utm_x_grid[j:j+ny_ext, i:i+nx_ext])
                                        block_center_y = np.mean(utm_y_grid[j:j+ny_ext, i:i+nx_ext])
                                        dist = (block_center_x - cx)**2 + (block_center_y - cy)**2
                                        if dist < best_dist:
                                            best_dist = dist
                                            ix = i
                                            iy = j
                                
                                x1_km = float(ds_mem.x[ix].item() if ds_mem.x.max().item() < 50000 else ds_mem.x[ix].item() / 1000.0)
                                y1_km = float(ds_mem.y[iy].item() if ds_mem.y.max().item() < 50000 else ds_mem.y[iy].item() / 1000.0)
                                
                                qa_node_info = (
                                    float(ds_mem.latitude.values[iy_closest, ix_closest]),
                                    float(ds_mem.longitude.values[iy_closest, ix_closest]),
                                    float(utm_x_grid[iy_closest, ix_closest]),
                                    float(utm_y_grid[iy_closest, ix_closest]),
                                    iy_closest - iy,
                                    ix_closest - ix
                                )
                                
                            ds_sub = ds_mem.isel(x=slice(ix, ix+nx_ext), y=slice(iy, iy+ny_ext))
                            
                            log_local(f"Laster ned {ds_sub.time.size} timer med fremtidsdata...")
                            t_v = ds_sub.air_temperature_ml.load().transpose('time', 'hybrid', 'y', 'x').values
                            q_v = ds_sub.specific_humidity_ml.load().transpose('time', 'hybrid', 'y', 'x').values
                            u_v = ds_sub.x_wind_ml.load().transpose('time', 'hybrid', 'y', 'x').values
                            v_v = ds_sub.y_wind_ml.load().transpose('time', 'hybrid', 'y', 'x').values
                            
                            t2m_var = next((v for v in ['air_temperature_2m'] if v in ds_sub), None)
                            if t2m_var:
                                t2m_v = ds_sub[t2m_var].load().squeeze().values
                                if t2m_v.ndim == 2: t2m_v = t2m_v[None, :, :]
                            else:
                                t2m_v = t_v[:, -1, :, :]

                            u10_var = next((v for v in ['x_wind_10m'] if v in ds_sub), None)
                            v10_var = next((v for v in ['y_wind_10m'] if v in ds_sub), None)
                            if u10_var and v10_var:
                                u10_v = ds_sub[u10_var].load().squeeze().values
                                v10_v = ds_sub[v10_var].load().squeeze().values
                                if u10_v.ndim == 2: u10_v = u10_v[None, :, :]
                                if v10_v.ndim == 2: v10_v = v10_v[None, :, :]
                            else:
                                u10_v = u_v[:, -1, :, :]
                                v10_v = v_v[:, -1, :, :]

                            cld_var = next((v for v in ['mass_fraction_of_cloud_liquid_water_in_air_ml', 'specific_cloud_liquid_water_content_ml'] if v in ds_sub), None)
                            cld_v = ds_sub[cld_var].load().transpose('time', 'hybrid', 'y', 'x').values if cld_var else np.zeros_like(t_v)
                            
                            # Snødekke på bakken for dynamisk GEO.DAT
                            sfc_snow_var = next((v for v in ['SFX_H_SNOW', 'surface_snow_thickness', 'liquid_water_content_of_surface_snow', 'surface_snow_amount'] if v in ds_sub), None)
                            sfc_snow_v = ds_sub[sfc_snow_var].load().squeeze().values if sfc_snow_var else np.zeros_like(t2m_v)
                            if sfc_snow_v.ndim == 2: sfc_snow_v = sfc_snow_v[None, :, :]

                            p_s_var = next((v for v in ['surface_air_pressure', 'air_pressure_at_sea_level'] if v in ds_sub), None)
                            p_s = ds_sub[p_s_var].load().values.reshape(ds_sub.time.size, ds_sub.y.size, ds_sub.x.size)
                            
                            prec_var = next((vn for vn in ['precipitation_amount_acc', 'precipitation_amount', 'total_precipitation'] if vn in ds_sub), None)
                            pr_a = ds_sub[prec_var].load().squeeze().values if prec_var else np.zeros_like(p_s)
                            if pr_a.ndim == 2: pr_a = pr_a[None,:,:]
                            
                            # --- Robusthet (V1.4.9): Fjern NaN før videre beregning og QA-uttrekk ---
                            # Solinnstråling (V1.4.10)
                            rad_var = next((v for v in ['surface_downwelling_shortwave_flux_in_air', 'surface_solar_radiation_downwards', 'integral_of_surface_net_downward_shortwave_flux_acc'] if v in ds_sub), None)
                            if rad_var:
                                rad_v = ds_sub[rad_var].load().squeeze().values
                                if rad_v.ndim == 2: rad_v = rad_v[None, :, :]
                            else:
                                rad_v = np.zeros_like(t2m_v)

                            t_v = np.nan_to_num(t_v, nan=283.15)
                            q_v = np.nan_to_num(q_v, nan=0.0)
                            u_v = np.nan_to_num(u_v, nan=0.0)
                            v_v = np.nan_to_num(v_v, nan=0.0)
                            t2m_v = np.nan_to_num(t2m_v, nan=283.15)
                            u10_v = np.nan_to_num(u10_v, nan=0.0)
                            v10_v = np.nan_to_num(v10_v, nan=0.0)
                            cct_v = np.nan_to_num(cct_v, nan=0.0)
                            ceil_v = np.nan_to_num(ceil_v, nan=9999.0)
                            rad_v = np.nan_to_num(rad_v, nan=0.0)
                            p_s = np.nan_to_num(p_s, nan=101325.0)
                            pr_a = np.nan_to_num(pr_a, nan=0.0)
                            cld_v = np.nan_to_num(cld_v, nan=0.0)
                            rain_v = np.nan_to_num(rain_v, nan=0.0)
                            ice_v = np.nan_to_num(ice_v, nan=0.0)
                            snow_v = np.nan_to_num(snow_v, nan=0.0)
                            graupel_v = np.nan_to_num(graupel_v, nan=0.0)
                            sfc_snow_v = np.nan_to_num(sfc_snow_v, nan=0.0)
                            
                            ap, b = get_hybrid_coeffs(ds_mem)
                            if ap is None: continue
                            
                            p_ml = calculate_pressure_ml(ds_sub, ap, b)
                            z_ml = calculate_height_ml_vec(p_ml, t_v, q_v, p_s[:p_ml.shape[0]])
                            rh_ml = calculate_rh(p_ml, t_v, q_v)
                            u_t, v_t = rotate_wind_to_utm(ds_sub, u_v, v_v, zone)
                            u10_t, v10_t = rotate_wind_to_utm(ds_sub, u10_v, v10_v, zone)
                            
                            pr = np.zeros_like(pr_a)
                            if pr_a.shape[0] > 1:
                                pr[1:] = np.diff(pr_a, axis=0)
                            pr = np.maximum(pr, 0.0) 
                            
                            times = pd.to_datetime(ds_sub.time.values)
                            
                            packet = {
                                'u': interpolate_to_levels_vec(z_ml, u_t, z_target, anchor_z=10.0, anchor_data=u10_t), 
                                'v': interpolate_to_levels_vec(z_ml, v_t, z_target, anchor_z=10.0, anchor_data=v10_t),
                                'u10': u10_t[:p_ml.shape[0]],
                                'v10': v10_t[:p_ml.shape[0]],
                                't': interpolate_to_levels_vec(z_ml, t_v, z_target, anchor_z=2.0, anchor_data=t2m_v), 
                                't2m': t2m_v[:p_ml.shape[0]],
                                'rh': interpolate_to_levels_vec(z_ml, rh_ml, z_target),
                                'q': interpolate_to_levels_vec(z_ml, q_v, z_target),
                                'p': interpolate_to_levels_vec(z_ml, p_ml, z_target), 
                                'graupel': interpolate_to_levels_vec(z_ml, graupel_v, z_target),
                                'ps': p_s[:p_ml.shape[0]], 
                                'pr': pr[:p_ml.shape[0]],
                                'clouds': cct_v[:p_ml.shape[0]],
                                'sfc_snow': sfc_snow_v[:p_ml.shape[0]],
                                'times': times
                                }

                            ds_meta = _load_meta(ds_sub)
                            ds.close()
                            
                            msg = f"  OK [Member: {m_idx}]"
                            if m_idx > 0:
                                msg = f"  OK [Plan B: Bruker Ensemble-medlem {m_idx}]"
                            log_local(msg)
                            
                            found = True
                            break
                        except Exception as e:
                            log_local(f"  [DEBUG EXCEPTION] {e}")
                            continue
                    if found: break
                except Exception as e:
                            log_local(f"  [DEBUG EXCEPTION] {e}")
                            continue
            if found: break
                
        if not packet:
            return "Klarte ikke å finne noen ferske prognosefiler på THREDDS."
            
        if q_out: q_out.put(('progress', 1))
        
        # QA extraction for forecast
        qa_series = []
        qy, qx = qa_node_info[4], qa_node_info[5]
        for it in range(len(packet['times'])):
            u10q, v10q = packet['u10'][it, qy, qx], packet['v10'][it, qy, qx]
            ws10q = np.sqrt(u10q**2 + v10q**2)
            wd10q = (270 - np.degrees(np.arctan2(v10q, u10q))) % 360
            qa_series.append({
                'Timestamp': packet['times'][it],
                'Temp_2m_C': packet['t2m'][it, qy, qx] - 273.15,
                'Wind_Speed_10m_ms': ws10q,
                'Wind_Dir_10m_deg': wd10q
            })
        
        t_start = packet['times'][0]
        start_str = t_start.strftime('%Y%m%d')
        out_filename = os.path.join(out_dir, f"MEPS_{t_start.strftime('%Y%m%d%H')}_{p_name}_PROGNOSE_3D.DAT")
        
        snow_map = (np.mean(packet['sfc_snow'], axis=0) > 0.01).astype(int)
        snow_map_path = os.path.join(out_dir, f"MEPS_{start_str}_{p_name}_PROGNOSE_snowmap.npy")
        np.save(snow_map_path, snow_map)
        # lagre MEPS-cellenes UTM-koordinater slik at snøkartet kan legges på CALMET-gitteret
        try:
            np.savez(snow_map_path.replace(".npy", "_grid.npz"), snow=snow_map,
                     x=np.asarray(utm_coords_sub[0], dtype=float), y=np.asarray(utm_coords_sub[1], dtype=float),
                     zone=int(zone))
        except Exception as e:
            log_local(f"Kunne ikke lagre koordinater for snøkartet: {e}")
        
        # Lagre også som en lesbar tekstfil for brukeren
        txt_path = snow_map_path.replace(".npy", ".txt")
        np.savetxt(txt_path, snow_map, fmt='%d')
        
        log_local(f"Genererte prognose snøkart for dynamisk GEO.DAT: {snow_map_path} (og {txt_path})")
        
        log_local(f"Genererer PROGNOSE 3D.DAT: {out_filename}")
        
        write_3dat_file_fixed(out_filename, ds_meta, z_target, packet['times'], 
                              packet['u'], packet['v'], packet['u10'], packet['v10'], 
                              packet['t'], packet['t2m'], 
                              packet['rh'], 
                              np.zeros_like(packet['t']), # q placeholder
                              packet['p'], packet['ps'], packet['pr'], 
                              packet['clouds'],
                              np.zeros_like(packet['t']), # cld

                              np.zeros_like(packet['t']), # rain
                              np.zeros_like(packet['t']), # ice
                              np.zeros_like(packet['t']), # snow
                              np.zeros_like(packet['t']), # graupel
                              zone, x1_km, y1_km)
        
        if q_out: q_out.put(('qa_data', (qa_series, qa_node_info)))
        return f"Prognose {start_str} fullført!"
        
    except Exception as e: return f"Prognose-kjøring krasjet: {e}"
