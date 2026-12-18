import LegalPage from "@/components/LegalPage";
import { CONTACT, OPERATOR, OPERATOR_ADDRESS } from "@/lib/legal";

export const metadata = { title: "Privacy Policy — Mindalgi" };


export default function Privacy() {
  return (
    <LegalPage title="Privacy Policy" updated="15 December 2026">
      <p>
        This policy explains what Mindalgi (&ldquo;we&rdquo;) collects when you use the Mindalgi creator studio, why, who
        it&apos;s shared with, and the choices you have. Questions: <a href={`mailto:${CONTACT}`}>{CONTACT}</a>.
      </p>

      <h2>What we collect</h2>
      <ul>
        <li><b>Account details:</b> your name, email address, and a one-way hash of your password (never the password itself).</li>
        <li><b>Sign-in and security records:</b> when you sign in, your session, the IP address used, failed sign-in attempts, and one-time links for confirming your email or resetting your password (stored only as hashes).</li>
        <li><b>Your content:</b> the ideas, scripts, storyboards, images, audio and videos you create or upload, and your studio settings.</li>
        <li><b>Videos you give the AI Video Clipper:</b> the long videos you upload, the direct video links you paste, and any live stream you choose to record, plus the transcripts and clips made from them. Transcription and finding moments run on Mindalgi&apos;s own server. Only if AI ranking is switched on is the transcript text of the candidate moments (never the video) sent to Anthropic, to help choose and title clips.</li>
        <li><b>TikTok data, if you connect TikTok:</b> your TikTok display name, username, avatar, follower and video counts, the list of your videos with their view, like, comment and share counts, and the access tokens TikTok issues (stored encrypted). We never see or store your TikTok password.</li>
        <li><b>Billing:</b> your plan, credit balance and usage. Card details are handled by Stripe and never reach our servers; we keep Stripe&apos;s customer and subscription references and your invoice history.</li>
        <li><b>Activity log:</b> a record of important account actions (for example a password change or a publication being approved) for security and support.</li>
      </ul>

      <h2>How we use it</h2>
      <ul>
        <li>To run the studio: create, store and render your content, and publish it when you approve.</li>
        <li>To secure your account: confirm your email, prevent abuse, and notify you of changes such as a new password.</li>
        <li>To bill you and keep track of credits, if you use a paid plan.</li>
        <li>To show you analytics about your own posts.</li>
      </ul>
      <p>We don&apos;t sell your data, we don&apos;t use advertising trackers, and we don&apos;t post or interact on TikTok without your approval.</p>

      <h2>Who we share it with</h2>
      <p>Only the services needed to do what you ask, and only the data each one needs:</p>
      <ul>
        <li><b>AI providers</b> (Anthropic, and any of OpenAI, Replicate, Cloudflare Workers AI, Runway, fal.ai or ElevenLabs that the studio is set up to use) receive the prompts, text and media needed to generate your content.</li>
        <li><b>TikTok</b> receives the videos and captions you choose to publish, through its official API.</li>
        <li><b>Stripe</b> processes payments.</li>
        <li><b>Our email provider</b> delivers account emails such as confirmation and password-reset links.</li>
        <li>Public sources used for trend research (such as YouTube, news sources and Wikipedia) receive search requests, not your personal data.</li>
      </ul>
      <p>We may also disclose data if the law requires it.</p>

      <h2>Cookies</h2>
      <p>We use one essential cookie to keep you signed in. It can&apos;t be read by scripts on the page and isn&apos;t used for tracking. We don&apos;t use analytics or advertising cookies.</p>

      <h2>How long we keep it</h2>
      <p>We keep your data while your account is open. Sign-in links expire within a day, and sessions expire after 30 days without use. You can delete your account yourself under Settings → Your data: this deletes your account and the content of the workspaces you own, including media files, and revokes the TikTok connection. We keep payment records as tax law requires, and a security log of account activity tied to an anonymous account number. You can also email <a href={`mailto:${CONTACT}`}>{CONTACT}</a>. Disconnecting TikTok removes your TikTok tokens and asks TikTok to revoke them.</p>

      <h2>Your choices and rights</h2>
      <ul>
        <li>You can view and change your account details, disconnect TikTok, and delete your content at any time.</li>
        <li>You can download a copy of your data (Settings → Your data → Download my data) and delete your account (Settings → Your data → Delete my account) at any time.</li>
        <li>Depending on where you live, you may have the right to access, correct, export or erase your personal data, or to object to how it&apos;s used. Email us and we&apos;ll respond.</li>
      </ul>

      <h2>Security</h2>
      <p>Passwords are hashed, provider keys and TikTok tokens are encrypted, and access to account data is limited by role. No system is perfectly secure; if we learn of a breach affecting your data we&apos;ll tell you.</p>

      <h2>Children</h2>
      <p>Mindalgi isn&apos;t intended for anyone under 18.</p>

      <h2>Who is responsible for your data</h2>
      {OPERATOR ? <p>{OPERATOR}{OPERATOR_ADDRESS ? `, ${OPERATOR_ADDRESS}` : ""} runs Mindalgi and is responsible for your data (the &ldquo;data controller&rdquo;). Contact: <a href={`mailto:${CONTACT}`}>{CONTACT}</a>.</p>
        : <p>Contact the team that runs Mindalgi at <a href={`mailto:${CONTACT}`}>{CONTACT}</a>.</p>}

      <h2>Changes</h2>
      <p>If we change this policy we&apos;ll update the date above, and tell you by email if the change is significant.</p>
    </LegalPage>
  );
}
