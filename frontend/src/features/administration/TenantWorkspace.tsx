import { useMemo } from "react";
import { tenantApi } from "../../services/api/phase1";
import type { Session, Tenant } from "../../services/api/phase1";
import { Domains } from "./Domains";
import { Members } from "./Members";

type Props = {
  tenant: Tenant;
  session: Session;
  signal: AbortSignal;
  onExpired: () => void;
  onOwnMembershipChanged: () => void;
};

export function TenantWorkspace({ tenant, session, signal, onExpired, onOwnMembershipChanged }: Props) {
  const api = useMemo(() => tenantApi(tenant.id, session.csrf, signal), [tenant.id, session.csrf, signal]);
  const capabilities = tenant.capabilities;
  return (
    <div className="tenant-workspace">
      {capabilities.includes("domains:read") && (
        <Domains api={api} canManage={capabilities.includes("domains:manage")} signal={signal} onExpired={onExpired} />
      )}
      {capabilities.includes("memberships:read") && (
        <Members api={api} canManage={capabilities.includes("memberships:manage")} signal={signal}
          accountId={session.account.id} onExpired={onExpired} onOwnMembershipChanged={onOwnMembershipChanged} />
      )}
    </div>
  );
}
