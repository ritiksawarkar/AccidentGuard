"""Run explicitly with python -I -B tests/calls_isolated.py [--mysql]."""
if __name__ != "__main__":
    raise RuntimeError("Use a fresh isolated process")

import asyncio
import concurrent.futures
import math
import secrets
import statistics
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from emergency_isolation import isolated
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jose import jwt

mysql = "--mysql" in sys.argv
with isolated(mysql) as factory:
    from app.routers import auth, calls, accidents, contacts, vehicles
    from app.models import User, Vehicle, Accident, EmergencyContact as Contact, Notification
    from app.models.call import CallDevice, CallWork, EmergencyCallSession as Call, CallParticipant as Member
    from app.services import call_worker as worker
    from app.services.call_orchestration_service import CallOrchestrationService as Service, lock, expire
    from app.utils.security import create_access_token
    from app.config import settings

    app = FastAPI()
    for api in (auth, calls, contacts, accidents, vehicles):
        app.include_router(api.router)
    client = TestClient(app, raise_server_exceptions=True)
    timings = {"report": [], "accept": [], "end": []}
    passed = []

    def check(name, condition):
        assert condition, name
        print("PASS", name)
        passed.append(name)

    def request(path, token=None, body=None, method=None, expect=200):
        started = time.perf_counter()
        response = client.request(method or ("GET" if body is None else "POST"), "/api/" + path,
                    headers={"Authorization": "Bearer " + token} if token else {}, json=body)
        if path == "accidents" and response.status_code == 201:
            timings["report"].append(time.perf_counter()-started)
        if response.status_code == 200 and path.split("/")[-1] in ("accept", "end") and path.startswith("calls/"):
            timings[path.split("/")[-1]].append(time.perf_counter()-started)
        if expect is not None:
            assert response.status_code == expect, (path, response.status_code, expect)
        return response

    def post(path, token, body=None, expect=200):
        return request(path, token, body or {}, "POST", expect)

    def data(response):
        return response.json()["data"]

    def device(token, label, installation=None):
        return post("auth/fcm-token", token, {"fcm_token":label,"installation_id":installation or label})

    def sos(token, vid, expect=201, **kwargs):
        return post("accidents", token, dict(vehicle_id=vid, request_id=uuid4().hex, **kwargs), expect)

    users = []
    for i in range(3):
        body = dict(full_name="Isolated "+str(i), email=f"test{i}@example.org",
                    phone_number=f"+1202555010{i}", password=secrets.token_hex(12))
        uid = data(post("auth/register", None, body, 201))["id"]
        token = data(post("auth/login",None,body))["access_token"]
        users.append((uid, token, body))
    (owner, a, profile), (responder,b,contact), (other,c,other_profile) = users
    v = data(post("vehicles",a,{"name":"Isolated","vehicle_number":"TEST"},201))["id"]
    email = profile["email"]
    key = settings.SECRET_KEY
    for label, t in [
        ("missing",None), ("invalid","malformed"), ("expired",create_access_token(dict(sub=email,role="user"),timedelta(days=-1))),
        ("no_exp",jwt.encode(dict(sub=email,role="user"),key)), ("no_sub",create_access_token(dict(role="user"))),
        ("signature",jwt.encode(dict(sub=email,role="user",exp=2100000000),secrets.token_hex(32))),
        ("hospital",create_access_token(dict(sub=email,role="hospital"))),
        ("wrong_role",create_access_token(dict(sub=email,role="other")))]:
        check("H_"+label, request("calls/active", t, expect=401).status_code==401)

    with factory() as db:
        db.get(User,other).is_active=False
        db.commit()
    check("H_inactive",request("calls/active",c,expect=401).status_code==401)
    with factory() as db:
        db.get(User,other).is_active=True
        db.commit()
    check("A_invalid_vehicle",sos(a,0,422).status_code==422)
    check("A_ownership",sos(b,v,404).status_code==404)
    for i, bad in enumerate([{"latitude":91,"longitude":0},{"latitude":0},{"longitude":181,"latitude":0},
                             {"impact_g":-1},{"impact_g":True},{"latitude":False,"longitude":0},{"location_source":"phone"},{"location_source":"other"}]):
        check("A_invalid_"+str(i),sos(a,v,422,**bad).status_code==422)
    check("A_no_contacts",data(sos(a,v))["call_status"]=="ALL_CONTACTS_UNREACHABLE")
    check("A_zero_vehicle",data(sos(a,v,latitude=0,longitude=0,location_source="vehicle",impact_g=0))["latitude"]==0)
    check("B_self",post("contacts",a,{"name":"Self","phone_number":profile["phone_number"]},400).status_code==400)
    def pair(owner_token, target, body, cid=None):
        code=data(post("contacts/pairing",target))["code"]
        params=dict(name="Contact",phone_number=body["phone_number"],pairing_code=code)
        return data(request("contacts"+("/"+str(cid) if cid else ""),owner_token,params,
                            "PUT" if cid else "POST",200 if cid else 201))["id"]
    raw=dict(name="Contact",phone_number=contact["phone_number"])
    cid=data(post("contacts",a,raw,201))["id"]
    check("B_no_implicit_link",data(request("contacts/invitations/received",b))==[])
    check("B_duplicate",post("contacts",a,dict(raw,phone_number="+1 202-555-0101"),409).status_code==409)
    pair(a,b,contact,cid)
    check("B_pending",data(sos(a,v))["call_session_id"] is None)
    decision=f"contacts/invitations/{cid}/"
    check("B_cross_account",post(decision+"accept",c,expect=404).status_code==404)
    post(decision+"reject",b)
    check("B_rejected",post(decision+"accept",b,expect=409).status_code==409)
    pair(a,b,contact,cid)
    post(decision+"accept",b)
    check("B_missing_device",data(sos(a,v))["call_session_id"] is None)
    device(b,"registration1","device1")
    device(b,"registration2","device1")
    with factory() as db:
        check("B_refresh",db.query(CallDevice).filter_by(user_id=responder).one().token=="registration2")
    device(c,"registration2","device2")
    with factory() as db:
        check("H_cross_registration",db.query(CallDevice).filter_by(user_id=responder).count()==0)
    device(b,"registration3","device1")
    device(a,"registration4","device0")
    def fixture():
        incident=data(sos(a,v))
        return incident["id"],incident["call_session_id"]
    def act(sid,action,token,expect=200):
        return post(f"calls/{sid}/{action}", token, expect=expect)
    def cancel(i,expect=200,token=a):
        return request(f"accidents/{i}/cancel",token,method="PUT",expect=expect)
    payload=dict(vehicle_id=v,request_id=uuid4().hex,latitude=0,longitude=0,location_source="phone")
    with patch.object(Service, "stage", side_effect=RuntimeError("rollback probe")):
        try:
            post("accidents",a,payload,201)
            raise AssertionError("Missing rollback")
        except RuntimeError as exc:
            assert str(exc) == "rollback probe"
    with factory() as db:
        check("H_rollback",db.query(Accident).filter_by(request_id=payload["request_id"]).first() is None)
    first=data(post("accidents",a,payload,201))
    lookup = "accidents/request/"+payload["request_id"]
    check("A_lookup",data(request(lookup,a))["id"] == first["id"] and request(lookup,b,expect=404).status_code==404)
    sid=first["call_session_id"]
    with factory() as db:
        check("A_association",db.get(Call,sid).accident_id==first["id"] and
            db.query(CallWork).filter_by(session_id=sid,event="INVITATION",user_id=responder).count()==1)
    replay=data(post("accidents",a,payload))
    check("A_lost_response",first["id"]==replay["id"] and sid==replay["call_session_id"] and sid)
    check("A_conflict",post("accidents",a,dict(payload,longitude=1),409).status_code==409)
    check("H_session",request(f"calls/{sid}",c,expect=403).status_code==403)
    check("H_token",act(sid,"token",b,403).status_code==403)
    check("H_cancel",cancel(first["id"],404,c).status_code==404)
    check("H_end",act(sid,"end",c,403).status_code==403)
    check("H_accept",act(sid,"accept",c,409).status_code==409)
    check("D_accept",data(act(sid,"accept",b))["session"]["connected_at"] is None)
    check("D_repeat",data(act(sid,"accept",b))["session"]["winning_contact_user_id"]==responder)
    for uid,t in [(owner,a),(responder,b)]:
        credentials=act(sid,"token",t).json()
        claims = jwt.decode(credentials["token"],settings.LIVEKIT_API_SECRET,algorithms=["HS256"])
        grant = claims["video"]
        check("E_grants_"+str(uid),claims["sub"]==str(uid) and grant["room"]==first.get("livekit_room_name",credentials["room_name"])
              and grant["canPublishSources"]==["microphone"] and not grant["canPublishData"] and claims["exp"]-claims["nbf"]<=300)
    probes=worker.due_calls(factory)
    probe=next(p for p in probes if p[0]==sid)
    worker.observe(factory,sid,probe[2],{str(owner)})
    with factory() as db:
        check("E_waiting",db.get(Call,sid).connected_at is None)
    worker.observe(factory,sid,probe[2],{str(owner),str(responder)})
    with factory() as db:
        check("E_duplicate_probe",db.get(Call,sid).connected_at is None)
        db.get(Call,sid).probe_after=datetime.utcnow()+timedelta(seconds=12)
        db.commit()
        newer=db.get(Call,sid).probe_after
    worker.observe(factory,sid,newer,{str(owner),str(responder)})
    with factory() as db:
        check("E_provider_evidence",db.get(Call,sid).connected_at is not None)
    act(sid,"end",a)
    with factory() as db:
        stopped=db.get(Call,sid).ended_at
    act(sid,"end",b)
    worker.observe(factory,sid,probe[2],{str(owner),str(responder)})
    with factory() as db:
        check("G_repeat_end",db.get(Call,sid).ended_at==stopped and db.get(Call,sid).status=="ENDED" and
              all(m.left_at for m in db.get(Call,sid).participants))
        check("H_cleanup_intent",db.query(CallWork).filter_by(session_id=sid,event="CLOSE_ROOM").count()==1)
    check("E_terminal_token",act(sid,"token",a,409).status_code==409)
    check("D_terminal_accept",act(sid,"accept",b,409).status_code==409)
    check("A_terminal_replay",data(post("accidents",a,payload))["call_session_id"] is None)
    i,s=fixture()
    cancel(i)
    cancel(i)
    check("G_cancel",act(s,"accept",b,409).status_code==409)
    i,s=fixture()
    with factory() as db:
        db.get(Call,s).invitation_started_at=datetime.utcnow()-timedelta(minutes=2)
        db.commit()
    check("D_expired",act(s,"accept",b,409).status_code==409)
    i,s=fixture()
    act(s,"reject",b)
    act(s,"reject",b)
    check("D_reject",all(r["id"]!=s for r in request("calls/active",b).json()))
    i,s=fixture()
    post(decision+"revoke",b)
    check("B_revoke",act(s,"accept",b,409).status_code==409)
    pair(a,b,contact,cid)
    post(decision+"accept",b)
    i,s=fixture()
    act(s,"accept",b)
    post(decision+"revoke",b)
    check("B_connected_revoke",act(s,"token",b,409).status_code==409)
    pair(a,b,contact,cid)
    post(decision+"accept",b)
    i,s=fixture()
    with factory() as db:
        jobs=db.query(CallWork).filter_by(session_id=s).all()
        check("H_queue",any(j.event=="INVITATION" and j.user_id==responder for j in jobs))
        for row in db.query(CallWork).filter(CallWork.session_id!=s):
            row.due=datetime.utcnow()+timedelta(minutes=10)
        db.commit()
    def tick():
        async def run_tick():
            # StaticPool has a single SQLite connection. The MySQL run uses independent workers.
            if not mysql:
                asyncio.get_running_loop().set_default_executor(concurrent.futures.ThreadPoolExecutor(1))
            await worker.tick(factory)
        asyncio.run(run_tick())
    def due():
        with factory() as db:
            for row in db.query(CallWork).filter_by(session_id=s,state="queued"):
                row.due=datetime.utcnow()-timedelta(seconds=1)
            db.commit()
    due()
    with patch.object(worker.NotificationService,"send",return_value="retry"):
        tick()
    due()
    with patch.object(worker.NotificationService,"send",return_value="accepted") as push:
        tick()
        check("C_data_minimal",push.call_count>=1 and all(set(x.args[1])=={"type","session_id","recipient_id","revision","expires_at_ms"} for x in push.call_args_list))
    with factory() as db:
        check("H_retry",db.query(CallWork).filter_by(session_id=s,event="INVITATION").one().attempts==2)
    act(s,"end",a)
    due()
    with patch.object(worker.NotificationService,"send",return_value="accepted"), patch.object(worker.livekit_service,"close",side_effect=TimeoutError):
        tick()
    due()
    with patch.object(worker.livekit_service,"close",return_value=None):
        tick()
    with factory() as db:
        row=db.query(CallWork).filter_by(session_id=s,event="CLOSE_ROOM").one()
        check("G_retry",row.attempts==2 and row.state=="closed")
        check("G_ringing_fanout",db.query(CallWork).filter_by(session_id=s,event="ENDED").count()==2)
    with factory() as db:
        row=db.query(CallWork).filter_by(session_id=s,event="CLOSE_ROOM").one()
        row.state="failed"
        row.attempts=10
        row.due=datetime.utcnow()-timedelta(seconds=2)
        db.commit()
    act(s,"end",a)
    with factory() as db:
        check("G_rescue",db.query(CallWork).filter_by(session_id=s,event="CLOSE_ROOM").one().state=="queued")
    i,s=fixture()
    act(s,"end",b,403)
    with factory() as db:
        db.get(Call,s).invitation_started_at=datetime.utcnow()-timedelta(seconds=36)
        db.commit()
    worker.due_calls(factory)
    with factory() as db:
        check("D_idle_expiry",db.get(Call,s).status=="EXPIRED")
    i,s=fixture()
    act(s,"accept",b)
    with factory() as db:
        db.get(Call,s).accepted_at=datetime.utcnow()-timedelta(seconds=100)
        db.commit()
    worker.due_calls(factory)
    with factory() as db:
        check("E_join_timeout",db.get(Call,s).status=="FAILED")
    i,s=fixture()
    with patch.object(worker.livekit_service,"generate_token",side_effect=RuntimeError):
        check("E_unavailable",act(s,"token",a,503).status_code==503)
    request(f"contacts/{cid}",a,method="DELETE")
    check("B_removed",act(s,"accept",b,409).status_code==409)
    cid=pair(a,b,contact)
    decision=f"contacts/invitations/{cid}/"
    post(decision+"accept",b)
    with factory() as db:
        db.get(User,responder).is_active=False
        db.commit()
    check("B_inactive",data(sos(a,v))["call_status"]=="ALL_CONTACTS_UNREACHABLE")
    with factory() as db:
        db.get(User,responder).is_active=True
        db.commit()
    i,s=fixture()
    with factory() as db:
        for row in db.query(CallWork).filter(CallWork.session_id!=s):
            row.due=datetime.utcnow()+timedelta(minutes=10)
        db.commit()
    due()
    with patch.object(worker.NotificationService,"send",return_value="invalid"):
        tick()
    with factory() as db:
        check("B_invalid",db.get(Call,s).status=="ALL_CONTACTS_UNREACHABLE" and
              db.query(CallDevice).filter_by(user_id=responder).count()==0 and
              db.query(CallWork).filter_by(session_id=s,event="CLOSE_ROOM").count()==1)
    device(b,"replacement","device1")
    device(a,"newvictim","device0")
    i,s=fixture()
    act(s,"accept",b)
    act(s,"end",b)
    with factory() as db:
        check("G_responder",db.get(Call,s).status=="ENDED")
    if mysql:
        from emergency_races import exercise
        exercise(locals())
    i,s=fixture()
    request("auth/profile",b,{"phone_number":"+12025550155"},method="PUT")
    check("B_phone_change",act(s,"accept",b,409).status_code==409)
    other_login=data(post("auth/login",None,profile))["access_token"]
    device(other_login,"fourth")
    post("auth/logout",a)
    check("H_logout",request("calls/active",a,expect=401).status_code==401)
    with factory() as db:
        check("B_independent_devices",db.query(CallDevice).filter_by(user_id=owner).count()==1)
    for label, times in timings.items():
        if times:
            values=sorted(t*1000 for t in times)
            print(label,len(times),"median/p95/max ms",*(round(x,2) for x in
                (statistics.median(values),values[math.ceil(len(values)*.95)-1],max(values))))
    print("TOTAL",len(passed))
