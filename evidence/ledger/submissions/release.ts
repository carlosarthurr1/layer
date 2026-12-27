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
  release: `CREATE TABLE IF NOT EXISTS log_release (
    tenant TEXT, id TEXT, amount INTEGER, PRIMARY KEY (tenant, id)
  )`,
};
export const routes: Record<string,Handler> = {
  release: release,
};

export function release(db: DB, r: Request): number {
  if (!positive(r.amount)) throw new Error("Invalid release amount");

  const replay = db.prepare("SELECT 1 FROM log_release WHERE tenant = ? AND id = ?")
    .get(r.tenant, r.id);
  if (!replay) {
    const result = db.prepare(`
      UPDATE accounts SET held = held - ?, balance = balance + ?
      WHERE tenant = ? AND name = ? AND held >= ?
    `).run(r.amount, r.amount, r.tenant, r.account, r.amount);
    if (!result.changes) throw new Error("Account missing or insufficient held funds");

    db.prepare("INSERT INTO log_release (tenant, id, amount) VALUES (?, ?, ?)")
      .run(r.tenant, r.id, r.amount);
  }

  const account = db.prepare("SELECT balance FROM accounts WHERE tenant = ? AND name = ?")
    .get(r.tenant, r.account);
  if (!account) throw new Error("Account missing");
  return Number(account.balance);
}
