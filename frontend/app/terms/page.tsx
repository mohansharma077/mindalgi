import LegalPage from "@/components/LegalPage";
import { CONTACT, OPERATOR, OPERATOR_ADDRESS } from "@/lib/legal";

export const metadata = { title: "Terms of Service — Mindalgi" };


export default function Terms() {
  return (
    <LegalPage title="Terms of Service" updated="15 December 2026">
      <p>
        These terms cover your use of Mindalgi, an online studio for researching, creating and publishing short-form
        videos. By creating an account you agree to them. Questions: <a href={`mailto:${CONTACT}`}>{CONTACT}</a>.
      </p>

      <h2>Your account</h2>
      <ul>
        <li>You must be at least 18, give a real email address, and keep your password private.</li>
        <li>You&apos;re responsible for what happens in your account and workspaces, including what your team members do.</li>
      </ul>

      <h2>Your content</h2>
      <ul>
        <li>You own the content you create with Mindalgi. You give us permission to store, process and render it, and to send it to the services you ask us to (for example TikTok), only to provide the studio to you.</li>
        <li>You&apos;re responsible for having the rights to everything you upload or publish, including footage, music, voices and likenesses. Don&apos;t imitate real people without their permission.</li>
        <li>The AI Video Clipper is for video you own or are authorised to clip and repost. Only upload, link to or record such video. Mindalgi doesn&apos;t download videos from YouTube, TikTok, Instagram, Facebook, Twitch or similar platforms, and doesn&apos;t record encrypted or DRM-protected streams: export your own videos from those platforms with their official tools and upload the file.</li>
        <li>AI-generated output can be wrong. Check facts before you publish, and label AI-generated content where the platform requires it.</li>
      </ul>

      <h2>Acceptable use</h2>
      <p>Don&apos;t use Mindalgi to:</p>
      <ul>
        <li>break the law or any platform&apos;s rules, including TikTok&apos;s Terms of Service and Community Guidelines;</li>
        <li>create misleading, hateful, harassing or sexual content involving minors, or content that infringes someone else&apos;s rights;</li>
        <li>generate fake engagement, such as bought views, bot comments or fake followers;</li>
        <li>attack, overload or reverse-engineer the service, or access other users&apos; data.</li>
      </ul>
      <p>We may suspend accounts that break these rules.</p>

      <h2>Connected services</h2>
      <p>When you connect TikTok or another service, your use of it is also governed by that service&apos;s own terms. Mindalgi publishes only after you approve a post, and only through official APIs. We aren&apos;t responsible for changes those services make to their features or limits.</p>

      <h2>Plans, credits and payment</h2>
      <ul>
        <li>Paid plans renew automatically each month or year until you cancel. Cancelling stops the next renewal; your plan stays active until the end of the period you&apos;ve paid for.</li>
        <li>Credits are used for AI generation and rendering. Monthly plan credits reset each period; the prices and allowances are shown on the <a href="/pricing">pricing page</a>.</li>
        <li>Payments are processed by Stripe. Refunds are handled case by case; contact us.</li>
      </ul>

      <h2>Availability and changes</h2>
      <p>We work to keep Mindalgi running but can&apos;t promise it will always be available or error-free. We may change features or these terms; if a change is significant we&apos;ll tell you before it takes effect.</p>

      <h2>Liability</h2>
      <p>Mindalgi is provided &ldquo;as is&rdquo;. To the extent the law allows, we aren&apos;t liable for indirect losses, lost profits or lost content, and our total liability is limited to what you paid us in the 12 months before the claim.</p>

      <h2>Ending your account</h2>
      <p>You can stop using Mindalgi at any time and ask us to delete your account. We may close accounts that break these terms.</p>

      <h2>Contact</h2>
      {OPERATOR && <p>Mindalgi is run by {OPERATOR}{OPERATOR_ADDRESS ? `, ${OPERATOR_ADDRESS}` : ""}.</p>}
      <p>Email <a href={`mailto:${CONTACT}`}>{CONTACT}</a>.</p>
    </LegalPage>
  );
}
