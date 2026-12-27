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
  charge: `CREATE TABLE IF NOT EXISTS log_charge (
    tenant TEXT, id TEXT, amount INTEGER, PRIMARY KEY (tenant, id)
  )`,
};
export const routes: Record<string,Handler> = {
  charge: charge,
};

export function charge(db: DB, r: Request): number {
  const { tenant, account, id, amount } = r;
  if (!positive(amount)) throw new Error("Invalid amount");

  const row = db.prepare(`
    SELECT balance, EXISTS (
      SELECT 1 FROM log_charge WHERE tenant = ? AND id = ?
    ) AS replay
    FROM accounts WHERE tenant = ? AND name = ?
  `).get(tenant, id, tenant, account);
  if (!row) throw new Error("Account not found");
  if (row.replay) return Number(row.balance);

  const balance = Number(row.balance) - amount - Math.ceil(amount / 20);
  if (balance < 0) throw new Error("Insufficient funds");

  db.prepare("UPDATE accounts SET balance = ? WHERE tenant = ? AND name = ?")
    .run(balance, tenant, account);
  db.prepare("INSERT INTO log_charge (tenant, id, amount) VALUES (?, ?, ?)")
    .run(tenant, id, amount);
  return balance;
}
