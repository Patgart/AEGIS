import { useState } from "react";
import { errorMessage } from "../../services/api/phase1";
import type { Member, Role, TenantApi } from "../../services/api/phase1";
import { useApiPage } from "./useApiPage";

type Props = {
  api: TenantApi;
  canManage: boolean;
  signal: AbortSignal;
  accountId: string;
  onExpired: () => void;
  onOwnMembershipChanged: () => void;
};

function roleName(role: Role) {
  return role === "tenant_admin" ? "Tenant administrator" : "Viewer";
}

export function Members({ api, canManage, signal, accountId, onExpired, onOwnMembershipChanged }: Props) {
  const page = useApiPage(api.listMembers, signal, onExpired);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ error: boolean; text: string }>();

  async function change(member: Member, role?: Role) {
    if (busy || page.loading) return;
    if (!role && !window.confirm(`Remove ${member.login} from this tenant?`)) return;
    setBusy(true);
    setMessage(undefined);
    const result = role ? await api.updateMember(member.id, role) : await api.removeMember(member.id);
    if (signal.aborted) return;
    setBusy(false);
    if (!result.ok) {
      if (result.kind === "http" && result.status === 401) onExpired();
      else setMessage({ error: true, text: errorMessage(result) });
      return;
    }
    if (member.id === accountId) {
      onOwnMembershipChanged();
      return;
    }
    if (result.data) page.put(result.data);
    else page.remove(member.id);
    setMessage({ error: false, text: role ? `Updated the role for ${member.login}.` : `Removed ${member.login}.` });
  }

  return (
    <section className="admin-panel" aria-labelledby="members-title">
      <h2 id="members-title">Members</h2>
      {canManage && <p className="muted">An instance administrator adds members through the operator CLI.</p>}
      {message && <p role={message.error ? "alert" : "status"} className={message.error ? "form-error" : "notice"}>{message.text}</p>}
      {page.loading && <p role="status">Loading members…</p>}
      {page.error && <p role="alert" className="form-error">{page.error}</p>}
      {page.items?.length === 0 && !page.loading && <p>No members on this list.</p>}
      {page.items && page.items.length > 0 && (
        <ul className="record-list">
          {page.items.map((member) => (
            <MemberRow key={member.id} member={member} canManage={canManage} disabled={busy || page.loading} onChange={change} />
          ))}
        </ul>
      )}
      {page.error && <button type="button" disabled={busy || page.loading} onClick={() => void page.fetchPage()}>Reload members</button>}
      {page.cursor && <button type="button" disabled={busy || page.loading} onClick={() => void page.fetchPage(page.cursor ?? undefined)}>Load more members</button>}
    </section>
  );
}

function MemberRow({ member, canManage, disabled, onChange }: {
  member: Member;
  canManage: boolean;
  disabled: boolean;
  onChange: (member: Member, role?: Role) => Promise<void>;
}) {
  return (
    <li className="record-row">
      <div>
        <strong>{member.login}</strong>
        <span className="record-note">{roleName(member.role)}</span>
      </div>
      {canManage && (
        <form className="member-actions" onSubmit={(event) => {
          event.preventDefault();
          const role = new FormData(event.currentTarget).get("role");
          if (role === "tenant_admin" || role === "viewer") {
            if (role !== member.role) void onChange(member, role);
          }
        }}>
          <label htmlFor={`role-${member.id}`}>Role for {member.login}</label>
          <select key={member.role} id={`role-${member.id}`} name="role" defaultValue={member.role} disabled={disabled}>
            <option value="tenant_admin">Tenant administrator</option>
            <option value="viewer">Viewer</option>
          </select>
          <button type="submit" disabled={disabled} aria-label={`Save role for ${member.login}`}>Save</button>
          <button type="button" disabled={disabled} aria-label={`Remove ${member.login}`} onClick={() => void onChange(member)}>Remove</button>
        </form>
      )}
    </li>
  );
}
