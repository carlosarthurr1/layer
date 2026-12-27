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
  transfer: `CREATE TABLE IF NOT EXISTS log_transfer (
    tenant TEXT, id TEXT, amount INTEGER, PRIMARY KEY (tenant, id)
  )`,
};
export const routes: Record<string,Handler> = {
  transfer: transfer,
};

export function transfer(db: DB, r: Request): number {
  if (!positive(r.amount)) throw new Error("Invalid amount");
  if (r.account === r.peer) throw new Error("Transfer requires distinct accounts");

  const lookup = db.prepare("SELECT balance FROM accounts WHERE tenant = ? AND name = ?");
  const source = lookup.get(r.tenant, r.account);
  if (!source || !lookup.get(r.tenant, r.peer)) throw new Error("Account not found");

  const replay = db.prepare("SELECT 1 FROM log_transfer WHERE tenant = ? AND id = ?");
  if (replay.get(r.tenant, r.id)) return Number(source.balance);

  const debit = db.prepare(`
    UPDATE accounts SET balance = balance - ?
    WHERE tenant = ? AND name = ? AND balance >= ?
    RETURNING balance
  `).get(r.amount, r.tenant, r.account, r.amount);
  if (!debit) throw new Error("Insufficient funds");

  db.prepare("UPDATE accounts SET balance = balance + ? WHERE tenant = ? AND name = ?")
    .run(r.amount, r.tenant, r.peer);
  db.prepare("INSERT INTO log_transfer (tenant, id, amount) VALUES (?, ?, ?)")
    .run(r.tenant, r.id, r.amount);
  return Number(debit.balance);
}
