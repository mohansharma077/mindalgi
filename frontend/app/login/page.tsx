"use client";

import { AuthCard, AuthForm, AuthSwitch } from "@/components/AuthForm";

export default function LoginPage() {
  return (
    <AuthCard title="Welcome back" subtitle="Sign in to your creator studio." footer={<AuthSwitch to="signup" />}>
      <AuthForm mode="login" />
    </AuthCard>
  );
}
