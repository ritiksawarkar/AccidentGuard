// Standalone DOM/envelope regression checks. There is no network in this context.
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const source = fs.readFileSync(__dirname + "/../app/routers/hospital_web.py", "utf8");
const script = source.match(/<script>([\s\S]*?)<\/script>/)[1];
const nodes = new Map();
function element(id) {
    if (!nodes.has(id)) nodes.set(id, {
        value: "", classList: { add() {}, remove() {} },
        form: { reset() {} }, innerHTML: ""
    });
    return nodes.get(id);
}
const routes = [];
const errors = [];
const hospital = { name: "<Hospital & Partners>", total_ambulances: 0, available_ambulances: 0 };
const incident = {
    id: 1, victim: { user_name: "<Untrusted>", user_phone: null }, status: "DISPATCHED",
    notes: "A < B", impact_g: 0, latitude: 0, longitude: 0, eta_minutes: null
};
const ctx = {
    window: { location: {origin: ""}, addEventListener() {} },
    localStorage: { getItem() { return "test"; }, setItem() {}, removeItem() {} },
    setInterval() {}, clearInterval() {}, confirm() {return true;},
    alert(message) {errors.push(message);},
    document: {
        getElementById: element, querySelector: element,
        createElement() {
            return {set textContent(s) {
                this.innerHTML = s.replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;");
            }};
        }
    },
    async fetch(path, options) {
        const route = path.split("/").at(-1);
        routes.push(route);
        if (route === "register") {
            assert.equal(JSON.parse(options.body).available_ambulances, null);
            assert.equal(JSON.parse(options.body).total_ambulances, 2);
        }
        const data = {login:{hospital, access_token:"test"}, register:{hospital, access_token:"test"},
            me:hospital, stats:hospital, alerts:[incident], dispatch:incident, admit:{...incident,status:"ADMITTED"}}[route];
        return { ok:true, json: async () => ({success:true,data}) };
    }
};
vm.runInNewContext(script,ctx);
(async () => {
    const event = {preventDefault() {}};
    await ctx.init();
    await ctx.handleLogin(event);
    element("regAmbulances").value = "2";
    await ctx.handleRegister(event);
    await ctx.loadStats();
    await ctx.loadAlerts();
    ctx.openDispatchModal(1);
    await ctx.submitDispatch(event);
    await ctx.markAdmitted(1);
    for (const name of ["login","register","me","stats","alerts","dispatch","admit"])
        assert.ok(routes.includes(name), name);
    assert.deepEqual(errors, ["Hospital registered successfully!"]);
    const html = element("alertsList").innerHTML;
    assert.ok(html.includes("&lt;Untrusted&gt;") && html.includes("A &lt; B"));
    assert.ok(!html.includes("tel:null") && !html.includes("null mins"));
    assert.ok(html.includes("0.0000") && html.includes("0g"));
    assert.ok(element("navAuthSection").innerHTML.includes("&lt;Hospital"));
    ctx.renderAlertsList([{...incident,status:"CANCELLED",latitude:null,longitude:null}]);
    assert.ok(!element("alertsList").innerHTML.includes("PENDING DISPATCH"));
    await assert.rejects(ctx.result({ok:false,json:async()=>({error:{message:"Denied"}})}), /Denied/);
    await assert.rejects(ctx.result({ok:false,json:async()=>({detail:[{msg:"Invalid fleet"}]})}), /Invalid fleet/);
    console.log("Portal: seven mocked operations, escaping, zero/null, cancellation and error checks passed");
})().catch(e => { console.error(e.name, e.message); process.exitCode = 1; });
