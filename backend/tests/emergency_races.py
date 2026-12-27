"""Only invoked by calls_isolated.py after checking the disposable MySQL datadir."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
from datetime import datetime, timedelta
from sqlalchemy import event


def exercise(env):
    factory, check, client = env["factory"], env["check"], env["client"]
    User, Call, Member = env["User"], env["Call"], env["Member"]
    Device, Contact = env["CallDevice"], env["Contact"]
    a, b, owner = env["a"], env["b"], env["owner"]
    responders = [b]
    with factory() as db:
        assert db.get_bind().url.database.startswith("agtest_")
        for i in range(1, 25):
            u = User(full_name="Synthetic", email=f"race{i}@example.org",
                     phone_number=f"+120255502{i:02d}", password_hash="x")
            db.add(u)
            db.flush()
            t = env["create_access_token"](dict(sub=u.email, role="user", user_id=u.id))
            responders.append(t)
            db.add(Contact(user_id=owner, name="Synthetic", contact_user_id=u.id,
                           phone_number=u.phone_number, paired_at=datetime.utcnow(), status="ACCEPTED"))
        db.commit()
    for i, t in enumerate(responders[1:]):
        env["device"](t, "registration-race"+str(i))

    def race(actions):
        sync = Barrier(len(actions))
        def run(fn):
            sync.wait(timeout=20)
            return fn()
        with ThreadPoolExecutor(len(actions)) as pool:
            return list(pool.map(run, actions))

    def op(sid, action, token):
        return lambda: env["act"](sid, action, token, None).status_code

    for size in (2,5,10,25):
        i, sid = env["fixture"]()
        outcomes = race([op(sid,"accept",t) for t in responders[:size]])
        with factory() as db:
            call = db.get(Call,sid)
            check(f"D_race_{size}",outcomes.count(200)==1 and outcomes.count(409)==size-1
                  and call.status=="CONNECTING" and call.connected_at is None
                  and [m.user_id for m in call.participants if m.status=="ACCEPTED"]==[call.winning_contact_user_id])
        win = responders[outcomes.index(200)]
        loser = responders[outcomes.index(409)]
        check(f"D_retry_{size}",op(sid,"accept",win)()==200 and op(sid,"token",loser)()==403)
        check(f"G_end_{size}",race([op(sid,"end",t) for t in [a,win]])==[200,200])
        with factory() as db:
            check(f"G_one_{size}",db.get(Call,sid).status=="ENDED" and db.query(env["CallWork"]).filter_by(
                session_id=sid,event="CLOSE_ROOM").count()==1)
    for action in ("reject","cancel","end","expire"):
        i,sid = env["fixture"]()
        if action == "expire":
            with factory() as db:
                db.get(Call,sid).invitation_started_at=datetime.utcnow()-timedelta(seconds=36)
                db.commit()
        second = {"reject":op(sid,"reject",responders[1]), "end":op(sid,"end",a),
                  "cancel":lambda:env["cancel"](i).status_code,
                  "expire":lambda:env["worker"].due_calls(factory)}[action]
        first, result = race([op(sid,"accept",b),second])
        with factory() as db:
            expected={"reject":"CONNECTING","end":"ENDED","cancel":"CANCELLED","expire":"EXPIRED"}[action]
            check("D_vs_"+action,first in (200,409) and db.get(Call,sid).status==expected
                  and (action!="expire" or first==409))
    i,sid = env["fixture"]()
    declines = race([op(sid,"reject",t) for t in responders]+[op(sid,"reject",b)])
    with factory() as db:
        check("D_all_decline",all(code==200 for code in declines) and db.get(Call,sid).status=="FAILED")
    payload=dict(vehicle_id=env["v"], request_id=uuid4().hex)
    results=race([lambda: env["post"]("accidents",a,payload,None) for _ in range(5)])
    check("A_concurrent",sum(r.status_code==201 for r in results)==1 and
        len({env["data"](r)["call_session_id"] for r in results})==1)
    raw=dict(name="Concurrent",phone_number="+12025550999")
    results=race([lambda: env["post"]("contacts",a,raw,None).status_code for _ in range(4)])
    check("B_concurrent",results.count(201)==1 and results.count(409)==3)
    env["pair"](a,b,env["contact"],env["cid"])
    def decide(action):
        return lambda: env["post"](env["decision"]+action,b,expect=None).status_code
    check("B_consent_race",sorted(race([decide("accept"),decide("reject")]))==[200,409])
    env["pair"](a,b,env["contact"],env["cid"])
    env["post"](env["decision"]+"accept",b)
