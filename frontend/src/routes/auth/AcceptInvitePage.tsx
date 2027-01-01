import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { authApi } from "@/api/auth";
import { AuthLayout } from "@/components/layout/AuthLayout";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Field, Input, PasswordInput } from "@/components/ui/Input";
import { useAuthStore } from "@/store/authStore";

const byteLength = (s: string) => new TextEncoder().encode(s).length;

const schema = z.object({
  invite_token: z.string().trim().min(1, "Paste your invite token."),
  full_name: z.string().trim().min(1, "Enter your name.").max(255),
  password: z
    .string()
    .min(8, "Password must be at least 8 characters.")
    .refine((v) => byteLength(v) <= 72, "Password is too long (72 bytes max)."),
});
type FormValues = z.infer<typeof schema>;

export function AcceptInvitePage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  const setSession = useAuthStore((s) => s.setSession);
  const [serverError, setServerError] = useState<string | null>(null);

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { invite_token: params.get("token") ?? "" },
  });

  async function onSubmit(values: FormValues) {
    setServerError(null);
    try {
      const tokens = await authApi.acceptInvite(values);
      // This may be a different user than whoever was signed in before.
      queryClient.clear();
      setSession(tokens);
      navigate("/", { replace: true });
    } catch (err) {
      setServerError(err instanceof Error ? err.message : "Something went wrong. Please try again.");
    }
  }

  return (
    <AuthLayout
      title="Join your team"
      subtitle="Set a password to accept your invitation."
      footer={
        <>
          Already have an account?{" "}
          <Link to="/login" className="font-medium text-ink underline decoration-line-strong underline-offset-4 transition-colors hover:decoration-ink">
            Sign in
          </Link>
        </>
      }
    >
      <form onSubmit={handleSubmit(onSubmit)} className="space-y-5" noValidate>
        {serverError && <Alert>{serverError}</Alert>}
        <Field label="Invite token" error={errors.invite_token?.message}>
          {(p) => <Input autoComplete="off" spellCheck={false} {...p} {...register("invite_token")} />}
        </Field>
        <Field label="Your name" error={errors.full_name?.message}>
          {(p) => <Input autoComplete="name" {...p} {...register("full_name")} />}
        </Field>
        <Field label="Password" error={errors.password?.message} hint="At least 8 characters.">
          {(p) => <PasswordInput autoComplete="new-password" {...p} {...register("password")} />}
        </Field>
        <Button type="submit" loading={isSubmitting} className="h-10 w-full">
          Accept invitation
        </Button>
      </form>
    </AuthLayout>
  );
}
