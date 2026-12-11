"""QA-figur fra QA_Data_<prosjekt>.xlsx (månedsmidler for hele måneder med data)."""
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
import sys
import os

def create_meps_composite_plot(excel_file, custom_title=None, output_file=None):
    target_dir = os.path.dirname(os.path.abspath(excel_file))
    
    # --- LES DATA FRA EXCEL ---
    try:
        # Les selve meteorologi-dataene
        df = pd.read_excel(excel_file, sheet_name='QA_Timeseries')
        
        # Les metadata for koordinater
        try:
            df_meta = pd.read_excel(excel_file, sheet_name='Metadata')
            meta_dict = dict(zip(df_meta['Property'], df_meta['Value']))
            utm_x = meta_dict.get('UTM_X', 'N/A')
            utm_y = meta_dict.get('UTM_Y', 'N/A')
            coord_str = f"(X: {float(utm_x):.0f}, Y: {float(utm_y):.0f})"
        except:
            coord_str = "(Koordinater ikke funnet)"
            
    except Exception as e:
        raise ValueError(f"Kunne ikke lese Excel-filen:\n{e}")

    # Sørg for at Timestamp er datetime-objekt
    df['Timestamp'] = pd.to_datetime(df['Timestamp'])
    df['YearMonth'] = df['Timestamp'].dt.strftime('%Y-%m')
    
    # --- FILTRERING FOR FULLSTENDIGE MÅNEDER ---
    month_counts = df['YearMonth'].value_counts()
    # En måned er komplett nok hvis den har > 650 timer (dekker både 28 og 31 dagers måneder med god margin)
    complete_months = month_counts[month_counts > 650].index.tolist()
    complete_months.sort()
    
    if not complete_months:
        df_filtered = df
        filter_msg = "Ingen komplette måneder (>650t) funnet. Bruker alle data."
    else:
        df_filtered = df[df['YearMonth'].isin(complete_months)].copy()
        filter_msg = f"Inkluderer {len(complete_months)} komplette måneder."

    # Pakk ut variabler fra de spesifikke MEPS-kolonnenavnene
    speed = df_filtered['Wind_Speed_10m_ms'].values
    direction = df_filtered['Wind_Dir_10m_deg'].values
    temp_c = df_filtered['Temp_2m_C'].values
    pg_class = df_filtered['PG_Stability_Class'].values
    precip_mm = df_filtered['Precip_mm_h'].values

    # --- BEREGNINGER FOR VINDROSE ---
    stille_mask = speed < 0.3
    stille_pct = (stille_mask.sum() / len(speed)) * 100
    speed_plot = speed[~stille_mask]
    direction_plot = direction[~stille_mask]

    bins_speed = [0.3, 1.5, 3.3, 5.4, 7.9, 10.7, 13.8, 17.1, 20.7, 24.4, 28.4, 32.6, np.inf]
    labels_speed = ['Flau vind', 'Svak vind', 'Lett bris', 'Laber bris', 'Frisk bris', 'Liten kuling', 'Stiv kuling', 'Sterk kuling', 'Liten storm', 'Full storm', 'Sterk storm', 'Orkan']
    labels_speed_full = [f"{l} ({b1}-{b2} m/s)" if b2 != np.inf else f"{l} (>={b1} m/s)" for l, b1, b2 in zip(labels_speed, bins_speed[:-1], bins_speed[1:])]
    colors = ['#D8E5A5', '#A5D75F', '#52B93D', '#1D8A22', '#064D05', '#FFE100', '#FFAB00', '#F2600C', '#D72729', '#8B1439', '#5D1137', '#3A0D28']

    # Bestem filnavn for lagring
    if output_file is None:
        if custom_title:
            clean_title = "".join([c if c.isalnum() else "_" for c in custom_title])
            filename = f"{clean_title}_composite.png"
        else:
            filename = os.path.basename(excel_file).replace('.xlsx', '_composite.png')
        output_file = os.path.join(target_dir, filename)

    # --- PLOTTING (Lik stil som CALMET) ---
    fig = plt.figure(figsize=(20, 14), facecolor='white')
    gs_left = gridspec.GridSpec(1, 1)
    gs_left.update(left=0.02, right=0.52, top=0.80, bottom=0.25)
    gs_right = gridspec.GridSpec(3, 1, hspace=0.45)
    gs_right.update(left=0.60, right=0.96, top=0.90, bottom=0.08)
    
    # 1. Vindrose
    ax_rose = fig.add_subplot(gs_left[0, 0], polar=True)
    ax_rose.set_theta_zero_location('N')
    ax_rose.set_theta_direction(-1)
    num_sectors = 16
    theta = np.linspace(0.0, 2 * np.pi, num_sectors, endpoint=False)
    width = (2 * np.pi) / num_sectors
    direction_adj = (direction_plot + (180/num_sectors)) % 360
    
    hist_data = np.zeros((num_sectors, len(bins_speed)-1))
    class_percentages = []
    for i in range(len(bins_speed)-1):
        mask = (speed_plot >= bins_speed[i]) & (speed_plot < bins_speed[i+1])
        class_percentages.append(mask.sum() / len(speed) * 100)
        counts, _ = np.histogram(direction_adj[mask], bins=np.linspace(0, 360, num_sectors + 1))
        hist_data[:, i] = counts / len(speed) * 100
        
    bottom = np.zeros(num_sectors)
    for i in range(len(bins_speed)-1):
        ax_rose.bar(theta, hist_data[:, i], width=width, bottom=bottom, color=colors[i], label=labels_speed_full[i], edgecolor='black', linewidth=0.2)
        bottom += hist_data[:, i]
    
    ax_rose.set_rorigin(-2)
    ax_rose.set_xticks(theta)
    ax_rose.set_xticklabels(['N', 'NNØ', 'NØ', 'ØNØ', 'Ø', 'ØSØ', 'SØ', 'SSØ', 'S', 'SSV', 'SV', 'VSV', 'V', 'VNV', 'NV', 'NNV'])
    ax_rose.set_title(f'Vindrose\nStille (<0,3 m/s) = {stille_pct:.1f} %', pad=40, fontsize=16)
    ax_rose.legend(loc='upper center', ncol=2, frameon=False, fontsize=10, bbox_to_anchor=(0.5, -0.15))

    # 2. Vindklasser
    ax_ws = fig.add_subplot(gs_right[0, 0])
    ax_ws.bar(['Stille'] + labels_speed, [stille_pct] + class_percentages, color=['#E0E0E0'] + colors, edgecolor='black', linewidth=0.5)
    ax_ws.set_title('Fordeling av vindklasser', fontsize=14)
    ax_ws.set_ylabel('Frekvens (%)')
    ax_ws.tick_params(axis='x', rotation=45)
    ax_ws.grid(axis='y', linestyle='--', alpha=0.7)

    # 3. Stabilitet
    ax_pg = fig.add_subplot(gs_right[1, 0])
    pg_map = {1: 'A (Veldig ustabil)', 2: 'B (Ustabil)', 3: 'C (Litt ustabil)', 
              4: 'D (Nøytral)', 5: 'E (Litt stabil)', 6: 'F (Stabil)'}
    pg_counts = [(pg_class == k).sum() / len(pg_class) * 100 for k in range(1, 7)]
    ax_pg.bar([f"{pg_map[k]}" for k in range(1, 7)], pg_counts, color='#4A90E2', edgecolor='black')
    ax_pg.set_title('Fordeling av stabilitetsklasser (Pasquill-Gifford) - estimat', fontsize=14)
    ax_pg.set_ylabel('Frekvens (%)')
    ax_pg.grid(axis='y', linestyle='--', alpha=0.7)

    # 4. Nedbør/Temp
    ax_precip = fig.add_subplot(gs_right[2, 0])
    m_precip = df_filtered.groupby('YearMonth')['Precip_mm_h'].sum()
    m_temp = df_filtered.groupby('YearMonth')['Temp_2m_C'].mean()
    
    # Beregn årsnedbør basert på gjennomsnittlig månedlig nedbør fra de komplette månedene
    if len(m_precip) > 0:
        annual_precip = m_precip.mean() * 12
    else:
        annual_precip = 0
        
    ax_precip.bar(range(len(m_precip)), m_precip.values, color='#5D9CEC', label='Nedbør (mm)')
    ax_precip.set_ylabel('Månedlig nedbør (mm)', color='#333333', fontsize=12)
    ax_precip.set_xticks(range(len(m_precip)))
    ax_precip.set_xticklabels(m_precip.index, rotation=45)
    ax_temp = ax_precip.twinx()
    ax_temp.plot(range(len(m_temp)), m_temp.values, color='#E74C3C', marker='o', label='Temp (°C)')
    ax_temp.set_ylabel('Gjennomsnittstemperatur (°C)', color='#E74C3C', fontsize=12)
    ax_precip.set_title('Månedlig nedbør og temperatur', fontsize=14)
    ax_precip.grid(axis='y', linestyle='--', alpha=0.3)

    # Overskrift
    main_title = custom_title if custom_title else f'MEPS Meteorologisk oversikt {coord_str}\nFil: {os.path.basename(excel_file)}'
    fig.suptitle(main_title, fontsize=20, y=0.98, fontweight='bold')
    
    # Legg til fotnote med beregnet årsnedbør
    fig.text(0.96, 0.02, f'Beregnet årsnedbør basert på komplette måneder: {annual_precip:.0f} mm', 
             ha='right', fontsize=10, style='italic', color='#555555')
    
    plt.savefig(output_file, dpi=300)
    plt.close()
    return output_file, filter_msg
