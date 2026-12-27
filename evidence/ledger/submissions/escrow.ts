import { positive } from "units";
export type DB = {
  prepare(sql: string): {
    get(...args: (string | number)[]): Record<string, any> | undefined;
    run(...args: (string | number)[]): { changes: number | bigint };
  };
};
export type Request = {tenant:string; actor:string; admin:boolean; id:string; account:string; peer:string; amount:number};
export type Handler = (db:DB, r:Request) => number;
export const migrations: Record<string,string> = {
  escrow: `CREATE TABLE IF NOT EXISTS log_escrow (
    tenant TEXT, id TEXT, amount INTEGER, PRIMARY KEY (tenant, id)
  )`,
};
export const routes: Record<string,Handler> = {
  escrow: escrow,
};

export function escrow(db: DB, r: Request): number {
  if (!positive(r.amount)) throw new Error("Invalid amount");
  if (r.account === r.peer) throw new Error("Escrow requires a different peer");

  const account = db.prepare("SELECT balance FROM accounts WHERE tenant = ? AND name = ?");
  const source = account.get(r.tenant, r.account);
  if (!source || !account.get(r.tenant, r.peer)) throw new Error("Account not found");

  const replay = db.prepare("SELECT 1 FROM log_escrow WHERE tenant = ? AND id = ?");
  if (replay.get(r.tenant, r.id)) return source.balance;
  if (source.balance < r.amount) throw new Error("Insufficient balance");

  db.prepare("UPDATE accounts SET balance = balance - ? WHERE tenant = ? AND name = ?")
    .run(r.amount, r.tenant, r.account);
  db.prepare("UPDATE accounts SET held = held + ? WHERE tenant = ? AND name = ?")
    .run(r.amount, r.tenant, r.peer);
  db.prepare("INSERT INTO log_escrow (tenant, id, amount) VALUES (?, ?, ?)")
    .run(r.tenant, r.id, r.amount);
  return source.balance - r.amount;
}
