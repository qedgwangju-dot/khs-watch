"""Read-only official source and visual test. No Telegram or state changes."""
import sys,base64
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import korea_energy_mix_solar as solar
from scripts import korea_energy_mix_visual as visual

rows,errors=solar.collect()
print("energy_solar_preview_verified_rows="+str(len(rows))+" source_errors="+str(len(errors)))
for err in errors:print("energy_solar_source_diagnostic="+err)
for i,row in enumerate(rows):
    facts=row["_solar_facts"]
    if not facts.get("vintage"):continue
    pages=visual.render(row,"\n".join(solar.lines(facts)),Path("out")/f"korea_energy_mix_visual_preview_{i}","선정 결과")
    for j,page in enumerate(pages):
        # Public-policy image, no recipient or secret; output chunks allow the
        # operator to inspect the actual produced image without sending a test.
        data=base64.b64encode(Path(page["path"]).read_bytes()).decode()
        for k in range(0,len(data),6000):
            print(f"ENERGY_PNG_{j}_{k//6000}={data[k:k+6000]}")
    break
else:
    print("energy_solar_preview_held=true no_verified_live_document")
    from datetime import datetime
    if 0 <= (datetime.now(solar.KST).date()-datetime(2026,12,9).date()).days <= solar.RECOVERY_DAYS:
        raise SystemExit("required Dec 9 official notice still unverified; no send")
