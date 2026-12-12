"""Lakes CALPUFF View-format: 3D.DAT 3.1 → 3D.DAT 2.1 (CRLF), som Lakes' CALMET leser.

Konverteringen (convert_file) er den samme som i mCALMET. Resultatet legges i en egen mappe,
CALMET_READY_3D_Lakes, sammen med CLOUD.DAT-filene og én samlet skyfil.
"""

import os
import shutil

LAKES_DIR = "CALMET_READY_3D_Lakes"


def convert_file(in_file, out_file):
    with open(in_file, 'r', encoding='utf-8') as fin:
        lines = fin.readlines()
        
    with open(out_file, 'w', encoding='utf-8', newline='\r\n') as fout:
        
        line_idx = 0
        nx = ny = nz = nt = 0
        
        while line_idx < len(lines):
            line = lines[line_idx].rstrip('\r\n')
            
            if line_idx == 0:
                fout.write(f"{'3D.DAT':<16}{'2.1':<16}{'CALMEPS extracted by Python':<64}\n")
                line_idx += 1
                continue
                
            if line_idx == 1:
                ncomm = int(line.strip())
                fout.write(line + "\n")
                line_idx += 1
                for _ in range(ncomm):
                    c_line = lines[line_idx].rstrip('\r\n')
                    fout.write(f"{c_line:<132}"[:132] + "\n")
                    line_idx += 1
                continue
                
            if line.strip() == '0  1  1  1  1  0' or len(line.split()) == 6:
                fout.write(line + "\n")
                line_idx += 1
                
                map_line = lines[line_idx].rstrip('\r\n')
                fout.write(map_line + "\n")
                parts = map_line.split()
                nx = int(parts[-3])
                ny = int(parts[-2])
                nz = int(parts[-1])
                line_idx += 1
                
                fout.write(lines[line_idx].rstrip('\r\n') + "\n")
                line_idx += 1
                
                time_line = lines[line_idx].rstrip('\r\n')
                parts = time_line.split()
                yyyy = parts[0][:10]
                nt = int(parts[1])
                fout.write(f"{yyyy}{nt:5d}{nx:4d}{ny:4d}{nz:4d}\n")
                line_idx += 1
                
                fout.write(lines[line_idx].rstrip('\r\n') + "\n")
                line_idx += 1
                
                for _ in range(nz):
                    fout.write(lines[line_idx].rstrip('\r\n') + "\n")
                    line_idx += 1
                    
                for _ in range(nx * ny):
                    fout.write(lines[line_idx].rstrip('\r\n') + "\n")
                    line_idx += 1
                
                for t in range(nt):
                    for j in range(ny):
                        for i in range(nx):
                            surf_line = lines[line_idx].rstrip('\r\n')
                            line_idx += 1
                            
                            dt_str = surf_line[0:10]
                            ix_val = int(surf_line[29:33])
                            jx_val = int(surf_line[33:36])
                            p_surf = float(surf_line[36:43])
                            rain = float(surf_line[43:48])
                            cl_val = int(surf_line[48:50])
                            
                            ce_val = float(surf_line[50:58])
                            rd_val = float(surf_line[58:66])
                            temp_surf = float(surf_line[66:74])
                            q2 = float(surf_line[74:82])
                            wd10 = float(surf_line[82:90])
                            ws10 = float(surf_line[90:98])
                            
                            fout.write(f"{dt_str}{ix_val:3d}{jx_val:3d}{p_surf:7.1f}{rain:5.2f}{cl_val:2d}{ce_val:8.1f}{rd_val:8.1f}{temp_surf:8.1f}{q2:8.2f}{wd10:8.1f}{ws10:8.1f}{0.0:8.1f}\n")
                            
                            for k in range(nz):
                                fout.write(lines[line_idx].rstrip('\r\n') + "\n")
                                line_idx += 1
                break


def export_lakes(files_3d, out_dir, project_name, log=print):
    """Konverterer de gitte 3D.DAT-filene og kopierer tilhørende CLOUD.DAT.

    Returnerer mappen med resultatet, eller None hvis det ikke var noe å konvertere.
    """
    files_3d = sorted(f for f in files_3d if f.endswith("_3D.DAT"))
    if not files_3d:
        return None
    lakes = os.path.join(out_dir, LAKES_DIR)
    os.makedirs(lakes, exist_ok=True)
    clouds = []
    for f in files_3d:
        base = os.path.basename(f)
        out = os.path.join(lakes, base.replace("_3D.DAT", "_Lakes.DAT"))
        convert_file(f, out)
        log(f"Lakes-format: {os.path.basename(out)}")
        cloud = f.replace("_3D.DAT", "_CLOUD.DAT")
        if os.path.exists(cloud):
            shutil.copy2(cloud, os.path.join(lakes, os.path.basename(cloud)))
            clouds.append(cloud)
    if clouds:
        # Skyfilene har ingen filhode: den samlede filen er postene etter hverandre (som ALL_CLOUD.DAT)
        merged = os.path.join(lakes, f"{project_name}_Samlet_CLOUD.DAT")
        with open(merged, "w", encoding="ascii", newline="\n") as fout:
            for c in clouds:
                with open(c, "r", encoding="ascii") as fin:
                    fout.write(fin.read())
        log(f"Samlet skyfil: {os.path.basename(merged)}")
    return lakes
