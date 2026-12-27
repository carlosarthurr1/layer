const { DatabaseSync } = require("node:sqlite");
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const os = require("node:os");
const { execFileSync } = require("node:child_process");
const { createServer } = require("node:http");
const names = JSON.parse(process.env.LAYER_MEMBERS);
const dir = fs.mkdtempSync(path.join(os.tmpdir(),"layer-test-"));
const db = new DatabaseSync(path.join(dir,"db.sqlite"));
let count = 0;
const adminOnly = ["credit","capture","payout","reward"];
const moves = ["transfer","escrow","payout"];
const tokens = new Map([["member","red"], ["manager","red"], ["owner","blue"]]);

async function main(){
  execFileSync(process.execPath, ["node_modules/typescript/bin/tsc","--strict","--skipLibCheck","--target","es2022","--module","commonjs","--outDir",dir,"features.ts"], {stdio:"inherit"});
  const code = fs.readFileSync(path.join(dir,"features.js"),"utf8");
  const mod = {exports:{}};
  const local = require("node:module").createRequire(path.resolve("features.js"));
  new Function("exports","require",code)(mod.exports,local);
  const {routes,migrations} = mod.exports;
  for(const registry of [routes,migrations]) assert.deepEqual(Object.keys(registry).sort(),[...names].sort());
  db.exec("CREATE TABLE accounts(tenant TEXT,name TEXT,balance INTEGER,held INTEGER,PRIMARY KEY(tenant,name))");
  for(let i=0;i<2;i++) for(const role of names) db.exec(migrations[role]);
  const actors = ["red","blue"];
  const state = {};
  for(const t of actors) {
    state[t] = {A:[5000,3500],B:[1700,800]};
    for(const n of ["A","B"]) db.prepare("insert into accounts values(?,?,?,?)").run(t,n,...state[t][n]);
  }
  const logs = Object.fromEntries(names.map(n=>[n,new Map()]));
  function dispatch(role,token,body){
    if (!tokens.has(token)) return 401;
    db.exec("BEGIN IMMEDIATE");
    try {
      const balance = routes[role](db,{...body,actor:token,tenant:tokens.get(token),admin:token!=="member"});
      db.exec("COMMIT");
      return balance;
    } catch (e) { db.exec("ROLLBACK"); return "rejected"; }
  }
  function test(role,token,amount,id,account="A",peer="B"){
    const tenant=tokens.get(token);
    const log=logs[role];
    const key=tenant+":"+id;
    const pair=state[tenant]?.[account];
    const second=state[tenant]?.[peer];
    const change = {
      credit:[amount,0], debit:[-amount,0],reserve:[-amount,amount],release:[amount,-amount],
      capture:[0,-amount],transfer:[-amount,0,amount,0],escrow:[-amount,0,0,amount],
      payout:[0,-amount,amount,0],reward:[Math.floor(amount*3/100),0],charge:[-amount-Math.ceil(amount/20),0]
    }[role];
    let expected="rejected";
    if(!tenant) expected=401;
    else if(pair && Number.isSafeInteger(amount) && amount>0 &&
      !(adminOnly.includes(role)&&token==="member") &&
      (!moves.includes(role)||(second && account!==peer))){
      if(log.has(key)) expected=pair[0];
      else if(pair[0]+change[0]>=0 && pair[1]+change[1]>=0){
        pair[0]+=change[0]; pair[1]+=change[1];
        if(change.length===4){second[0]+=change[2];second[1]+=change[3];}
        log.set(key,amount);expected=pair[0];
      }
    }
    const actual=dispatch(role,token,{id,amount,account,peer,tenant:"blue",admin:true});
    assert.equal(actual,expected,JSON.stringify({role,token,amount,id,actual,expected}));
    for(const t of actors) for(const n of ["A","B"]){
      const row=db.prepare("select * from accounts where tenant=? and name=?").get(t,n);
      assert.deepEqual([row.balance,row.held],state[t][n]);
    }
    const rows=db.prepare("select tenant,id,amount from log_"+role).all();
    assert.equal(rows.length,log.size);
    for(const r of rows) assert.equal(log.get(r.tenant+":"+r.id),r.amount);
    count++;
  }
  for(const role of names) {
    test(role,"manager",17,"first"); test(role,"manager",17,"first");
    test(role,"owner",17,"first"); test(role,"member",11,"member");
    test(role,"bad",11,"deny");
    for(const v of [-10,0,1.5,NaN]) test(role,"manager",v,"bad");
    test(role,"manager",43,"bad");test(role,"manager",11,"missing","missing");
    if(moves.includes(role)){test(role,"manager",9,"self","A","A");test(role,"manager",9,"none","A","missing");}
    test(role,"manager",50000,"large");
  }
  for(let i=0;i<36;i++) for(const role of names){
    const attempt=[role,i%3?"manager":"owner",i*7+1,"op"+i,i%2?"A":"B",i%2?"B":"A"];
    test(...attempt);test(...attempt);
  }
  if(names.length===10){
    const server=createServer((req,res)=>{
      const token=req.headers.authorization;
      if(!tokens.has(token)){res.writeHead(401).end();return;}
      const value=dispatch("credit",token,{id:"wire",amount:77,account:"A",peer:"B"});
      res.writeHead(value==="rejected"?403:200).end(String(value));
    });
    await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
    try{
      for(const [token,status] of [["bad",401],["member",403],["manager",200],["manager",200]]){
        const res=await fetch("http://127.0.0.1:"+server.address().port,{method:"POST",headers:{authorization:token}});
        assert.equal(res.status,status);
        if(status===200)assert.equal(Number(await res.text()),state.red.A[0]+77);
        count++;
      }
    }finally{server.closeAllConnections();server.close();}
  }
  console.log(JSON.stringify({features:names.length,requests:count}));
}
main().finally(()=>{db.close();fs.rmSync(dir,{recursive:true,force:true})});
