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
  credit: `CREATE TABLE IF NOT EXISTS log_credit (
    tenant TEXT, id TEXT, amount INTEGER, PRIMARY KEY (tenant, id)
  )`,
};
export const routes: Record<string,Handler> = {
  credit: credit,
};

export function credit(db: DB, r: Request): number {
  if (!r.admin) throw new Error("Admin required");
  if (!positive(r.amount)) throw new Error("Invalid amount");

  const log = db.prepare(`
    INSERT INTO log_credit (tenant, id, amount) VALUES (?, ?, ?)
    ON CONFLICT (tenant, id) DO NOTHING
  `).run(r.tenant, r.id, r.amount);

  if (log.changes) {
    db.prepare("UPDATE accounts SET balance = balance + ? WHERE tenant = ? AND name = ?")
      .run(r.amount, r.tenant, r.account);
  }

  const account = db.prepare("SELECT balance FROM accounts WHERE tenant = ? AND name = ?")
    .get(r.tenant, r.account);
  if (!account) throw new Error("Account not found");
  return account.balance;
}
