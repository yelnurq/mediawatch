JOBS_YT=[["https://www.youtube.com/shorts/5j82c4kCkts", "1WIN"], ["https://www.youtube.com/shorts/0Ph6zg5ZxFg", "1WIN / Lucky Jet"], ["https://www.youtube.com/shorts/LAt_0NX8Zi0", "Lucky Jet"], ["https://www.youtube.com/shorts/VjqpFYhJMCw", "1WIN"], ["https://www.youtube.com/shorts/9eQGX_InPq4", "1WIN / Lucky Jet"], ["https://www.youtube.com/shorts/YsNhTQD8eIs", "Lucky Jet"], ["https://www.youtube.com/shorts/JjKOyPGGbAg", "Lucky Jet"], ["https://www.youtube.com/shorts/ZTmInxAY_1Y", "1WIN / Lucky Jet"], ["https://www.youtube.com/shorts/D83RZwiZKy0", "1xbet / 1win"], ["https://www.youtube.com/shorts/WF4GgD5tSnQ", "Lucky Jet"], ["https://www.youtube.com/shorts/JXq_6LjXqno", "1WIN"], ["https://www.youtube.com/shorts/Hl2RJi0mvdI", "1WIN"], ["https://www.youtube.com/shorts/wmXOd4XGw5c", "Melbet"], ["https://www.youtube.com/shorts/bW3KE1jNtvw", "1xBet"], ["https://www.youtube.com/shorts/w2K1f-RxwhQ", "Lucky Jet"], ["https://www.youtube.com/shorts/D1yLuRo2isM", "1WIN"], ["https://www.youtube.com/shorts/3m3PHuDkEaY", "Lucky Jet"], ["https://www.youtube.com/shorts/YtngDETheqI", "1WIN / Lucky Jet / Mines"], ["https://www.youtube.com/shorts/-7kragUp14s", "1WIN / Lucky Jet"], ["https://www.youtube.com/shorts/embrC_FwIHA", "1WIN / Lucky Jet"], ["https://www.youtube.com/shorts/b99CpWqFdT0", "1WIN / Lucky Jet"]]
JOBS_IG=[["https://www.instagram.com/reel/DW39S0LijZr/", "казино / Leon"], ["https://www.instagram.com/reel/DU78aV2Ev9i/", "Lucky Jet"], ["https://www.instagram.com/reel/DUatszfgn73/", "1Win / Lucky Jet"], ["https://www.instagram.com/reel/DVC--Z0ALLl/", "Aviator / Lucky Jet"], ["https://www.instagram.com/reel/DZL3i-nie0q/", "Megapari"], ["https://www.instagram.com/reel/DTzOEbPDI8S/", "1Win"], ["https://www.instagram.com/reel/DPEoWBliPs5/", "1xBet"], ["https://www.instagram.com/reel/DZS1f6ms6My/", "казино"], ["https://www.instagram.com/reel/DNtJ29MWB0H/", "Lucky Jet"], ["https://www.instagram.com/reel/DNurYo5WJDI/", "Lucky Jet"], ["https://www.instagram.com/reel/Cwuziziodic/", "Lucky Jet"], ["https://www.instagram.com/reel/C5lGGzONQAC/", "Aviator / Lucky Jet"], ["https://www.instagram.com/lucky_jet_best/", "Lucky Jet"], ["https://www.instagram.com/reel/DYXUEM1oG45/", "Lucky Jet"], ["https://www.instagram.com/p/CqSxBMZLvRM/", "Lucky Jet"], ["https://www.instagram.com/reel/C8G08VQhuyi/", "1Win / Lucky Jet"], ["https://www.instagram.com/reel/C7HTx8AIxyA/", "1Win / Lucky Jet"], ["https://www.instagram.com/reel/C5PQTUStCq6/", "Lucky Jet"], ["https://www.instagram.com/reel/DNiy70axqMM/", "казино"], ["https://www.instagram.com/reel/DX_5zrrtZfk/", "Monie point"], ["https://www.instagram.com/p/DYBzMbZldNI/", "онлайн ставки"], ["https://www.instagram.com/reel/C_DKIXJyIGR/", "1WIN / Lucky Jet"], ["https://www.instagram.com/reel/DKWJMqNJnjX/", "1WIN / Aviator"], ["https://www.instagram.com/reel/DIJUQ2goZ3W/", "1WIN / Aviator"], ["https://www.instagram.com/reel/DMub4MjsYqa/", "1WIN / Mines / Lucky Jet"], ["https://www.instagram.com/reel/DZiSdVYMag-/", "1WIN"], ["https://www.instagram.com/reel/DFXAi68IQct/", "Aviator / 1WIN"], ["https://www.instagram.com/reel/DYHCyiVsCna/", "1WIN / Aviator"]]

import json, time, sys
from app.database import SessionLocal
from app.providers import media_fetch
from app.routers.media import _process_media, _ingest_source
from app.models import Video, Case
MODE = sys.argv[1] if len(sys.argv)>1 else "yt"
PLATFORM = "YouTube" if MODE=="yt" else "Instagram"
DL_TIMEOUT = 180 if MODE=="yt" else 60
OUT = "/tmp/batch_%s.json" % MODE
JOBS = JOBS_YT if MODE=="yt" else JOBS_IG
results=[]; ok=0; fail=0; skip=0
for i,(url,brand) in enumerate(JOBS,1):
    if MODE=="ig" and i>10 and ok<3:
        print("EARLY-STOP: only %d/%d succeeded after 10 attempts; IG blocked -> manual upload"%(ok,i-1),flush=True)
        break
    db=SessionLocal()
    try:
        sid=url.rstrip("/").split("/")[-1]
        if db.query(Video).filter(Video.url.contains(sid)).first():
            skip+=1; results.append({"url":url,"status":"skip","expert_brand":brand})
            print("[%d/%d] SKIP dup %s"%(i,len(JOBS),url),flush=True); db.close(); continue
        data=media_fetch.download(url, max_seconds=180, max_mb=50, timeout=DL_TIMEOUT)
        if not data:
            fail+=1; results.append({"url":url,"status":"download_fail","expert_brand":brand})
            print("[%d/%d] FAIL dl %s"%(i,len(JOBS),url),flush=True); db.close(); continue
        res=_process_media(db, data=data, filename="v.mp4", content_type="video/mp4",
                           platform=PLATFORM, media_url=url, source=_ingest_source(db), actor="batch-import")
        cid=res.get("case_id")
        if cid:
            c=db.get(Case,cid)
            if c is not None: c.review_notes=("expert_brand: %s"%brand)[:480]; db.commit()
        bd=res.get("risk_breakdown") or {}
        fired=[k for k,v in bd.items() if (v or 0)>=50]
        ok+= 1 if res.get("status")=="ok" else 0
        results.append({"url":url,"status":res.get("status"),"case_id":cid,"risk":res.get("risk_score"),
            "category":res.get("category"),"brands":res.get("brands") or [],
            "ocr":(res.get("ocr_text") or "")[:300],"transcript":(res.get("transcript") or "")[:300],
            "fired":fired,"expert_brand":brand})
        print("[%d/%d] OK %s risk=%s %s | %s"%(i,len(JOBS),cid,res.get("risk_score"),res.get("category"),url),flush=True)
    except Exception as e:
        fail+=1; results.append({"url":url,"status":"error","error":str(e)[:160],"expert_brand":brand})
        print("[%d/%d] ERR %s: %s"%(i,len(JOBS),url,str(e)[:90]),flush=True)
    finally:
        try: db.close()
        except Exception: pass
    json.dump(results, open(OUT,"w"), ensure_ascii=False)
    time.sleep(1.0)
print("DONE mode=%s ok=%d fail=%d skip=%d"%(MODE,ok,fail,skip),flush=True)
