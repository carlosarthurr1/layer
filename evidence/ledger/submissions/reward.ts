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
  reward: "CREATE TABLE IF NOT EXISTS log_reward (tenant TEXT, id TEXT, amount INTEGER, PRIMARY KEY(tenant,id))",
};
export const routes: Record<string,Handler> = {
  reward: reward,
};

export function reward(db: DB, r: Request): number {
  if (!r.admin) throw new Error("Admin required");
  if (!positive(r.amount)) throw new Error("Invalid amount");

  const account = db.prepare("SELECT balance FROM accounts WHERE tenant = ? AND name = ?");
  const current = account.get(r.tenant, r.account);
  if (!current) throw new Error("Account not found");

  const logged = db.prepare(
    "INSERT INTO log_reward (tenant, id, amount) VALUES (?, ?, ?) ON CONFLICT(tenant, id) DO NOTHING"
  ).run(r.tenant, r.id, r.amount);
  if (!logged.changes) return Number(current.balance);

  const cents = Number(BigInt(r.amount) * 3n / 100n);
  db.prepare("UPDATE accounts SET balance = balance + ? WHERE tenant = ? AND name = ?")
    .run(cents, r.tenant, r.account);
  return Number(current.balance) + cents;
}
