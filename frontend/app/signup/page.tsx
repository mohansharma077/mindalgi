"use client";

import { AuthCard, AuthForm, AuthSwitch } from "@/components/AuthForm";

export default function SignupPage() {
  return (
    <AuthCard title="Start creating" subtitle="One account for the whole studio: ideas, scripts, AI video, clipping, editing and publishing." footer={<AuthSwitch to="login" />}>
      <AuthForm mode="signup" />
    </AuthCard>
  );
}
