import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Check, Copy, UserPlus } from "lucide-react";
import { tenantsApi } from "@/api/tenants";
import type { InviteResponse, PendingInviteResponse } from "@/api/types";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Field, Input } from "@/components/ui/Input";
import { FullPageSpinner } from "@/components/ui/Spinner";
import { useToast } from "@/components/ui/Toast";
import { formatDateTime } from "@/lib/format";
import { useAuthStore } from "@/store/authStore";

const schema = z.object({
  email: z.email("Enter a valid email address."),
});
type FormValues = z.infer<typeof schema>;

export function TeamPage() {
  const isAdmin = useAuthStore((s) => s.user?.role === "admin");
  if (!isAdmin) {
    return (
      <Alert tone="info">Only workspace admins can manage the team. Ask an admin if you need to invite someone.</Alert>
    );
  }
  return <TeamAdmin />;
}

function inviteStatus(invite: PendingInviteResponse): { label: string; tone: "success" | "warning" | "neutral" } {
  if (invite.accepted_at) return { label: "Accepted", tone: "success" };
  if (invite.already_registered) return { label: "Unavailable - already registered", tone: "neutral" };
  if (new Date(invite.expires_at).getTime() < Date.now()) return { label: "Expired", tone: "neutral" };
  return { label: "Pending", tone: "warning" };
}

function TeamAdmin() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [created, setCreated] = useState<InviteResponse | null>(null);
  const [copied, setCopied] = useState(false);

  const { data: invites, isLoading, error } = useQuery({
    queryKey: ["tenant", "invites"],
    queryFn: tenantsApi.listInvites,
  });

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<FormValues>({ resolver: zodResolver(schema), defaultValues: { email: "" } });

  const invite = useMutation({
    // Invites are always for the "member" role for now (admin invites are hidden in the UI).
    mutationFn: (values: FormValues) => tenantsApi.createInvite({ email: values.email, role: "member" }),
    onSuccess: (result) => {
      setCreated(result);
      setCopied(false);
      reset();
      void queryClient.invalidateQueries({ queryKey: ["tenant", "invites"] });
    },
  });

  const inviteLink = created ? `${window.location.origin}/accept-invite?token=${encodeURIComponent(created.invite_token)}` : "";

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(inviteLink);
      setCopied(true);
    } catch {
      toast.error("Could not copy automatically - select the link and copy it manually.");
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Team</h1>
        <p className="text-sm text-slate-500">Invite teammates to your workspace.</p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Invite a teammate</CardTitle>
        </CardHeader>
        <CardBody className="space-y-4">
          <form
            onSubmit={handleSubmit((v) => invite.mutate(v))}
            className="flex flex-wrap items-start gap-3"
            noValidate
          >
            <div className="min-w-60 flex-1">
              <Field label="Email" error={errors.email?.message}>
                {(p) => <Input type="email" autoComplete="off" {...p} {...register("email")} />}
              </Field>
            </div>
            <Button type="submit" loading={invite.isPending} className="mt-6">
              <UserPlus className="size-4" aria-hidden /> Send invite
            </Button>
          </form>

          {invite.error && <Alert>{invite.error.message}</Alert>}

          {created && (
            <Alert tone="info">
              <p className="font-medium">Invite created for {created.email}.</p>
              <p className="mt-1 text-xs">
                Email delivery isn&apos;t set up, so share this link yourself. It&apos;s shown only once and expires{" "}
                {formatDateTime(created.expires_at)}.
              </p>
              <div className="mt-2 flex items-center gap-2">
                <input
                  readOnly
                  value={inviteLink}
                  aria-label="Invite link"
                  onFocus={(e) => e.currentTarget.select()}
                  className="min-w-0 flex-1 rounded border border-brand-200 bg-white px-2 py-1 text-xs text-slate-700"
                />
                <Button size="sm" variant="secondary" onClick={copyLink}>
                  {copied ? <Check className="size-3.5" aria-hidden /> : <Copy className="size-3.5" aria-hidden />}
                  {copied ? "Copied" : "Copy"}
                </Button>
              </div>
            </Alert>
          )}
        </CardBody>
      </Card>

      <Card className="overflow-x-auto">
        <CardHeader>
          <CardTitle>Invitations</CardTitle>
        </CardHeader>
        {isLoading ? (
          <FullPageSpinner />
        ) : error ? (
          <CardBody>
            <Alert>{error.message}</Alert>
          </CardBody>
        ) : !invites || invites.length === 0 ? (
          <EmptyState icon={UserPlus} title="No invitations yet" description="Invites you send will show up here." />
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-100 text-xs uppercase tracking-wide text-slate-400">
              <tr>
                <th className="px-5 py-3 font-medium">Email</th>
                <th className="px-5 py-3 font-medium">Role</th>
                <th className="px-5 py-3 font-medium">Status</th>
                <th className="px-5 py-3 font-medium">Sent</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {invites.map((i) => {
                const s = inviteStatus(i);
                return (
                  <tr key={i.id}>
                    <td className="px-5 py-3 text-slate-900">{i.email}</td>
                    <td className="px-5 py-3 text-slate-600 capitalize">{i.role}</td>
                    <td className="px-5 py-3">
                      <Badge tone={s.tone}>{s.label}</Badge>
                    </td>
                    <td className="px-5 py-3 whitespace-nowrap text-slate-600">{formatDateTime(i.created_at)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
