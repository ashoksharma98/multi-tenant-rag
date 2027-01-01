import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Check, Copy, UserPlus } from "lucide-react";
import { tenantsApi } from "@/api/tenants";
import type { InviteResponse, PendingInviteResponse } from "@/api/types";
import { Page } from "@/components/layout/Page";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader, CardTitle } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Field, Input } from "@/components/ui/Input";
import { SkeletonRows } from "@/components/ui/Skeleton";
import { Table, TableBody, TableHead, Td, Th } from "@/components/ui/Table";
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
      <Page title="Team">
        <Alert tone="info">Only workspace admins can manage the team. Ask an admin if you need to invite someone.</Alert>
      </Page>
    );
  }
  return <TeamAdmin />;
}

function inviteStatus(invite: PendingInviteResponse): { label: string; tone: "success" | "warning" | "neutral" } {
  if (invite.accepted_at) return { label: "Accepted", tone: "success" };
  if (invite.already_registered) return { label: "Already registered", tone: "neutral" };
  if (new Date(invite.expires_at).getTime() < Date.now()) return { label: "Expired", tone: "neutral" };
  return { label: "Pending", tone: "warning" };
}

function TeamAdmin() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const [created, setCreated] = useState<InviteResponse | null>(null);
  const [copied, setCopied] = useState(false);

  const { data: invites, error } = useQuery({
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
      toast.error("Could not copy the link. Select it and copy it yourself.");
    }
  }

  return (
    <Page title="Team" description="Invite people to your workspace.">
      <Card>
        <CardBody className="space-y-4">
          <form onSubmit={handleSubmit((v) => invite.mutate(v))} className="flex flex-col gap-3 sm:flex-row" noValidate>
            <div className="flex-1">
              <Field label="Email" error={errors.email?.message} hint="They join as a member. Only admins can invite people.">
                {(p) => <Input type="email" autoComplete="off" placeholder="name@company.com" {...p} {...register("email")} />}
              </Field>
            </div>
            <Button type="submit" loading={invite.isPending} className="h-10 sm:mt-6.5">
              Create invite
            </Button>
          </form>

          {invite.error && <Alert>{invite.error.message}</Alert>}

          {created && (
            <div key={created.id} role="status" className="animate-rise rounded-lg bg-wash p-4">
              <p className="font-medium text-ink">Share this link with {created.email}</p>
              <p className="mt-0.5 text-ink-soft">
                We don&apos;t send it by email. It&apos;s shown only once and expires {formatDateTime(created.expires_at)}.
              </p>
              <div className="mt-3 flex gap-2">
                <Input
                  readOnly
                  value={inviteLink}
                  aria-label="Invite link"
                  onFocus={(e) => e.currentTarget.select()}
                  className="h-9 min-w-0 flex-1 text-ink-soft"
                />
                <Button variant="secondary" onClick={copyLink}>
                  {copied ? <Check className="size-4" aria-hidden /> : <Copy className="size-4" aria-hidden />}
                  {copied ? "Copied" : "Copy link"}
                </Button>
              </div>
            </div>
          )}
        </CardBody>
      </Card>

      {error ? (
        <Alert>{error.message}</Alert>
      ) : (
        <Card className="overflow-hidden">
          <CardHeader>
            <CardTitle>Invitations</CardTitle>
          </CardHeader>
          {!invites ? (
            <SkeletonRows rows={3} />
          ) : invites.length === 0 ? (
            <EmptyState icon={UserPlus} title="No invitations yet" description="People you invite appear here." />
          ) : (
            <Table>
              <TableHead>
                <tr>
                  <Th>Email</Th>
                  <Th className="hidden sm:table-cell">Role</Th>
                  <Th>Status</Th>
                  <Th className="hidden text-right sm:table-cell">Sent</Th>
                </tr>
              </TableHead>
              <TableBody>
                {invites.map((i) => {
                  const status = inviteStatus(i);
                  return (
                    <tr key={i.id} className="transition-colors hover:bg-canvas">
                      <Td className="w-full max-w-0 min-w-40 truncate text-ink" title={i.email}>
                        {i.email}
                      </Td>
                      <Td className="hidden capitalize sm:table-cell">{i.role}</Td>
                      <Td>
                        <Badge tone={status.tone}>{status.label}</Badge>
                      </Td>
                      <Td className="hidden text-right whitespace-nowrap sm:table-cell">{formatDateTime(i.created_at)}</Td>
                    </tr>
                  );
                })}
              </TableBody>
            </Table>
          )}
        </Card>
      )}
    </Page>
  );
}
