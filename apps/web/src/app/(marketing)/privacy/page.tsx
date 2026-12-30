import { ScrollBox } from "@/components/site/ScrollBox";
import Link from "next/link";

import { LegalFacts, LegalPage, type LegalSection } from "@/components/marketing/legal/LegalPage";
import { SubprocessorTable } from "@/components/marketing/legal/SubprocessorTable";
import { LEGAL, grievanceDays, operatorName, publicLocation } from "@/lib/legal";
import { SITE_NAME } from "@/lib/marketing/site";
import { pageMetadata } from "@/lib/marketing/seo";

export const metadata = pageMetadata({
  title: "Privacy Policy",
  description: `How ${SITE_NAME} collects, uses, shares, keeps and deletes personal data, including Instagram, Facebook and WhatsApp data, and your GDPR, CCPA and DPDP rights.`,
  path: "/privacy",
});

const N = SITE_NAME;
const email = LEGAL.contactEmail;
const mail = <a href={`mailto:${email}`}>{email}</a>;

// Grounded in the built system: BUILD_SPEC §5.9, C-056 and C-067 (retention and deletion),
// C-049/C-053 (email and push), C-057 (Sentry scrubbing), C-145 (one server in AWS Mumbai,
// nightly backups kept at most 30 days: infra/vm/backup.sh), C-149 (billing and Sentry off until
// configured), FR-PRV-01/02 and SEC-11/12, the growth-plan integrations (C-103 Sheets, C-116 Shopify,
// C-120 Razorpay, GR-28 website chat, GR-29 Facebook Pages) and the purge jobs (jobs/tasks/purge.py).
// C-144 checked it against Meta's Platform Terms §4, the DPDP Act and Rules, and Google's API
// Services User Data Policy. C-156 added the GDPR mechanics (roles, legal bases, transfers, rights by
// region), the CCPA section and the shared subprocessor list (lib/subprocessors.ts). The AI runs on
// Amazon Bedrock (AWS, Mumbai, with cross-region inference). NOT reviewed by a lawyer (no lawyer
// budget, C-156).
function sections(): LegalSection[] {
  const operator = operatorName(LEGAL);
  const where = publicLocation();
  return [
    {
      id: "who-we-are",
      title: "Who we are and what this covers",
      body: (
        <>
          <p>
            {N} is run by {operator} (&quot;we&quot;, &quot;us&quot;), a sole proprietorship registered in India and based
            in {where}. This policy explains how we handle personal data when you visit our website, when you use the {N}{" "}
            app, and when you message or comment on a business or creator that uses {N}, on Instagram, Facebook, WhatsApp,
            Telegram, YouTube or a website chat.
          </p>
          <LegalFacts />
          <h3>Our role</h3>
          <ul>
            <li>
              <strong>Your account data</strong> (for example your name, email, workspace and billing details): we decide
              how it is used and are responsible for it. We are its <strong>controller</strong> under the GDPR and its Data
              Fiduciary under India&apos;s Digital Personal Data Protection Act, 2023 (DPDP Act).
            </li>
            <li>
              <strong>Your customers&apos; and followers&apos; data</strong> (the messages, comments, contacts and profiles
              that arrive from Instagram, Facebook, WhatsApp, Telegram, YouTube and website chat, or that a business adds): the business or
              creator that connected the account decides why it is processed, and is its controller (and Data Fiduciary).
              We process it on their behalf and on their instructions, as their <strong>processor</strong> (Data
              Processor), under our <Link href="/dpa">Data Processing Agreement</Link>.
            </li>
          </ul>
          <p>
            If you messaged or commented on a business or creator that uses {N}, they are your first point of contact for
            your data, and their own privacy notice applies. You can also write to us and we&apos;ll help them respond.
          </p>
        </>
      ),
    },
    {
      id: "what-we-collect",
      title: "What we collect",
      body: (
        <>
          <h3>Your account and workspace</h3>
          <p>
            Your name, email address and profile photo, through our sign-in provider Clerk (including Google sign-in if you
            use it). Your workspace&apos;s name, time zone, members and their roles, your settings and your notification
            choices. If you signed up from a link with campaign tags (<code>utm_source</code>, <code>utm_medium</code>,{" "}
            <code>utm_campaign</code>), those tags, saved with your account so we can see which posts bring sign-ups.
          </p>
          <h3>The accounts you connect</h3>
          <p>
            When you connect an Instagram professional account, a Facebook Page or a WhatsApp Business number, Meta gives us
            the account&apos;s ID, username, Page name or phone number, name and profile picture, the permissions you
            granted, and access tokens that let {N} act for the account. We never ask for or receive your Instagram or
            Facebook password, and we store access tokens encrypted. When you connect a YouTube channel, Google gives us the
            channel&apos;s ID, name, handle and picture, and a token we store encrypted; see{" "}
            <a href="#google-user-data">Google user data</a>. When you connect a Telegram account, Telegram gives us the
            account&apos;s ID, name and username, a connection ID we store encrypted, and which rights you gave our bot.
          </p>
          <h3>Messages, comments and the people who send them</h3>
          <ul>
            <li>
              Instagram direct messages, Messenger messages to a connected Facebook Page, and WhatsApp messages sent to and
              from your connected accounts: text, photos, videos, voice notes and other attachments, reactions, and whether
              each was sent, delivered and read.
            </li>
            <li>
              Telegram messages in the private chats you let our bot into, from when you connect: text, attachments, edits
              and deletions, and the name, username and profile picture of the person you are chatting with. We keep a copy
              of the picture, which we delete with the account&apos;s data. You choose the chats in Telegram. We drop Telegram&apos;s own service messages, such as login codes, without storing them.
            </li>
            <li>Comments and replies on your Instagram posts and Reels and on your Facebook Page&apos;s posts.</li>
            <li>
              What Meta shares about the people who message or comment: their name, username, profile picture, WhatsApp
              phone number, the ad or link a chat started from, and whether they follow your Instagram account (used only
              for the optional follow nudge).
            </li>
          </ul>
          <h3>Website chat</h3>
          <p>
            If a business adds {N}&apos;s chat to its website, we receive the messages a visitor sends, the name and email
            address they choose to give, their answer to any marketing consent question (with the words shown and the
            time), the page&apos;s address, and their IP address, which we use only to limit abuse. Once the visitor
            opens the chat, it keeps a random visitor ID in their browser so the conversation continues on their next
            visit. Replies may come from our AI (see <a href="#ai">AI features and Amazon Bedrock</a>), and the
            chat says so, with a link to the business&apos;s privacy notice.
          </p>
          <h3>Contacts, orders and consent</h3>
          <p>
            The contact details a business keeps about its customers in {N}: names, phone numbers, email addresses, notes,
            tags and custom fields; orders with their items, amounts, delivery address and payment status; and records of
            each customer&apos;s consent to marketing messages, including when and how it was given or withdrawn.
          </p>
          <h3>Content you add</h3>
          <p>
            Your knowledge base (text, the content of web pages you link, and files you upload), product catalogue,
            automations, sequences, scheduled posts and messages, captions, and the photos and videos you upload. {N} can
            also show your posts&apos; and account&apos;s insights, such as reach, views and saves. These are totals Meta
            gives us when you grant its insights permission, not data about the individual people who saw a post.
          </p>
          <h3>What the AI produces</h3>
          <p>
            The analysis of messages and comments (intent, sentiment, lead score, language, topics and spam), conversation
            and comment summaries, suggested replies, knowledge gaps, and your questions to Ask {N} with its answers.
          </p>
          <h3>Billing</h3>
          <p>
            Your plan and subscription status. Card and other payment details go to Dodo Payments, which runs checkout; we
            never see or store full card numbers.
          </p>
          <h3>Technical data</h3>
          <p>
            IP addresses and request details, used to keep the service secure and limit abuse; error reports; records of
            AI credit use; and, if you turn on phone notifications, your browser&apos;s push subscription.
          </p>
          <h3>How you use the app</h3>
          <p>
            Inside the signed-in app we record which pages you open and which buttons you use, errors and actions that fail,
            and replays of the page layout with every piece of text and everything you type hidden. These are tied to your
            account ID and workspace ID, never your name, email address or phone number, and never the messages or comments
            on screen. We use PostHog for this, in the EU, without cookies. It doesn&apos;t run on the public website.
          </p>
        </>
      ),
    },
    {
      id: "how-we-use-it",
      title: "How we use it, and our legal bases",
      body: (
        <>
          <p>
            For the data we control, this table shows each purpose and the legal basis we rely on under the GDPR (Article
            6(1)). For your customers&apos; and followers&apos; data, the business or creator chooses the legal basis; we
            only process it to provide {N} to them.
          </p>
          <ScrollBox label="Purposes and their legal basis">
            <table>
              <thead>
                <tr>
                  <th scope="col">Purpose</th>
                  <th scope="col">Data</th>
                  <th scope="col">Legal basis</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>
                    Run your account and workspace: show your conversations, send your replies and automated messages, publish
                    posts, run automations and the AI features you use, and connect the tools you choose
                  </td>
                  <td>Account, workspace and connected-account details, content you add</td>
                  <td>Performing our contract with you (Art. 6(1)(b))</td>
                </tr>
                <tr>
                  <td>Email and push notifications, the weekly digest, and messages about your account</td>
                  <td>Email address, push subscription, notification choices</td>
                  <td>Contract (Art. 6(1)(b)); you can turn the optional ones off in Settings</td>
                </tr>
                <tr>
                  <td>Plans, AI credits and, once paid plans open, billing</td>
                  <td>Plan, subscription status, AI credit use</td>
                  <td>Contract (Art. 6(1)(b)); keeping tax and accounting records the law requires (Art. 6(1)(c))</td>
                </tr>
                <tr>
                  <td>Answer you when you contact support</td>
                  <td>What you send us, your account details</td>
                  <td>Contract (Art. 6(1)(b)) or our legitimate interest in answering you (Art. 6(1)(f))</td>
                </tr>
                <tr>
                  <td>Keep {N} secure, prevent abuse and spam, limit request rates and fix errors</td>
                  <td>IP addresses, request details, error reports with message text removed</td>
                  <td>Our legitimate interest in a secure, working service for everyone (Art. 6(1)(f))</td>
                </tr>
                <tr>
                  <td>See how the app is used and which features fail, so we can fix and improve them</td>
                  <td>Account and workspace IDs, pages and clicks in the app, error reports, layout replays with all text hidden</td>
                  <td>Our legitimate interest in a working, improving service (Art. 6(1)(f)); you can object</td>
                </tr>
                <tr>
                  <td>Meet our legal obligations, and establish or defend legal claims</td>
                  <td>What the obligation or claim needs</td>
                  <td>Legal obligation (Art. 6(1)(c)); legitimate interest (Art. 6(1)(f))</td>
                </tr>
              </tbody>
            </table>
          </ScrollBox>
          <p>
            Where we rely on legitimate interests, we have weighed them against your rights, and you can object (see{" "}
            <a href="#your-rights">Your rights</a>). Under India&apos;s DPDP Act we process your account data for the
            purposes you give it to us for, and you can withdraw consent at any time.
          </p>
          <p>
            <strong>We don&apos;t sell personal data, we don&apos;t use it for advertising, and we don&apos;t train AI
            models on it.</strong>{" "}
            We don&apos;t send marketing emails. People at {N} look at a workspace&apos;s data only when you ask us for
            help, to investigate a problem or abuse, or when the law requires it.
          </p>
        </>
      ),
    },
    {
      id: "meta-data",
      title: "Data from Instagram, Facebook and WhatsApp",
      body: (
        <>
          <p>When a business or creator connects an account, Meta&apos;s platforms send us:</p>
          <ul>
            <li>
              <strong>Instagram:</strong> the account&apos;s ID, username, name and profile picture; direct messages,
              including replies to and mentions in stories, with their photos, videos, voice notes, stickers and reactions;
              comments and replies on posts and Reels; the posts {N} publishes for the account; the account&apos;s and its
              posts&apos; insights (totals such as reach, views, likes, comments, shares, saves, profile visits and
              follows); and, for the people who
              message or comment, their name, username, profile picture, whether they follow the account, and the ad or
              link a chat started from.
            </li>
            <li>
              <strong>Facebook Pages:</strong> the Page&apos;s ID and name; Messenger messages to the Page; comments on the
              Page&apos;s posts; the posts {N} publishes to the Page; its followers and its posts&apos; insights (totals
              such as views, reach, clicks and shares); and the name and profile picture Meta shares for the people
              who write.
            </li>
            <li>
              <strong>WhatsApp:</strong> the business number&apos;s ID, display name and phone number; messages sent to and
              from it, including photos, videos, voice notes, documents, locations, button replies and orders; whether each
              message was delivered and read; and the customer&apos;s WhatsApp phone number, profile name and the ad a chat
              started from.
            </li>
            <li>The access tokens and permissions the account holder granted.</li>
          </ul>
          <p>
            <strong>Why:</strong> only to provide {N} to that business or creator: its inbox, replies, AI drafts and
            automations, publishing and analytics. We don&apos;t sell this data, use it for ads, share it with data brokers,
            or use it to build profiles of people across businesses.
          </p>
          <p>
            <strong>Deleting it:</strong>
          </p>
          <ul>
            <li>
              Disconnecting an account deletes its access token at once, and no new messages or comments arrive for it.
              What was already stored stays in the workspace until the business deletes it, except for a YouTube channel, whose
              data is deleted within 7 days.
            </li>
            <li>
              Deleting an account&apos;s data (Delete account and data, in Connections) disconnects it at once and
              removes everything stored for it 15 days later (within 7 days for a YouTube channel), unless the business reconnects it before then. Deleting the
              workspace, or a deletion request through Instagram or Facebook, removes everything stored for the account
              within 24 hours. Raw events from Meta are deleted after 30 days in any case.
            </li>
            <li>
              Anyone can ask: on our <Link href="/data-deletion">data deletion page</Link>, or by emailing {mail}. See{" "}
              <a href="#deleting">Deleting your data</a>.
            </li>
          </ul>
          <p>
            We use Meta&apos;s official APIs and follow Meta&apos;s Platform Terms. Meta&apos;s own privacy policy covers
            what happens on its platforms.
          </p>
        </>
      ),
    },
    {
      id: "ai",
      title: "AI features and Amazon Bedrock",
      body: (
        <>
          <p>
            {N}&apos;s AI features run on Amazon Bedrock, a service of Amazon Web Services (AWS), in its Asia Pacific (Mumbai) region: analysing messages and comments, drafting and sending
            replies, summaries, captions and hashtags, searching your knowledge base, and answering Ask {N} questions.
            Replies are drafted from the business&apos;s own knowledge base and the conversation. For each task we send
            AWS the text it needs, such as a message with the recent conversation and the relevant parts of the knowledge
            base, and the model returns the result. The models are Kimi K2.5 and Amazon Titan Text Embeddings. AWS runs
            them, and the companies that made them don&apos;t receive your data. Some requests may be processed in other AWS
            Asia Pacific regions.
          </p>
          <p>
            Under{" "}
            <a href="https://aws.amazon.com/service-terms/" rel="noopener noreferrer">
              AWS&apos;s terms for Amazon Bedrock
            </a>
            , AWS doesn&apos;t store what we send, or what it returns, to train AI models, and doesn&apos;t share it with
            the model providers. We don&apos;t use your data to train AI models either.
          </p>
          <ul>
            <li>
              Telegram messages reach the AI only for accounts whose owner agreed to it: our bot asks in Telegram, before
              anything is connected, and names Amazon Bedrock.
            </li>
            <li>
              Each connected account has an AI mode: <strong>Off</strong>, <strong>Suggest</strong> (the AI drafts, a person
              sends) or <strong>Auto</strong> (the AI replies by itself when it&apos;s confident, and hands anything else to a
              person). Auto sends without a person reviewing the reply, and only if the business turns it on.
            </li>
            <li>
              With AI analysis turned off for an account, its messages and comments aren&apos;t sent to AWS for analysis
              or summaries. Features you use on purpose, like a suggested reply or Ask {N}, still send the text they need.
            </li>
            <li>
              New workspaces add a short line, &quot;Sent by an automated assistant&quot;, to the messages their automations
              and Auto mode send. A business can change or remove it (Settings → Workspace).
            </li>
            <li>
              Ask {N} reads your workspace&apos;s data to answer. It never sends, changes or deletes anything by itself:
              it can prepare drafts, and suggest an automation (saved switched off) or a contact segment, which is saved
              only if a member approves it.
            </li>
          </ul>
          <h3>Automated decisions</h3>
          <p>
            The AI drafts and sends replies, scores leads, flags likely spam and, if a business turns it on, hides spam
            comments. These help a business run its inbox; none of them makes a decision that has a legal or similarly
            significant effect on anyone. A person at the business can review and change any of them, and the business can
            switch Auto mode and spam hiding off at any time. AI output can be wrong; our{" "}
            <Link href="/terms#ai-features">Terms of Service</Link> explain who is responsible for what the AI sends.
          </p>
        </>
      ),
    },
    {
      id: "ai-connections",
      title: "Connecting AI apps (MCP)",
      body: (
        <>
          <p>
            A member can connect {N} to an AI app they use, such as Claude, ChatGPT or Codex, through our MCP server (
            <Link href="/mcp">how it works</Link>). The member signs in to {N}, picks one workspace and chooses what the app
            may do, or uses an API key they made. The AI app then asks {N} for data, or asks it to do something, when the
            member asks the AI.
          </p>
          <ul>
            <li>
              <strong>What the AI app receives.</strong> Only what a tool returns for the member&apos;s request, and only
              what that member&apos;s role can see in that workspace: for example published and scheduled posts, analytics, comment
              summaries, or the recent messages of a conversation they asked about. Messages and comments written by
              customers are marked as third-party content.
            </li>
            <li>
              <strong>YouTube stays in {N}.</strong> An AI app never receives YouTube data from us: not the channel, its
              videos, comments or figures. It can only prepare a YouTube post, with a video from the media library, that
              waits in {N}. Nothing is sent to YouTube until a person opens it in {N}, checks it and approves it.
            </li>
            <li>
              <strong>The AI provider is the member&apos;s choice.</strong> What the AI app receives is processed by that
              app&apos;s provider (for example Anthropic or OpenAI) under the member&apos;s own agreement with them, not on{" "}
              {N}&apos;s behalf. That provider is not one of our subprocessors. A business decides whether its members may
              connect AI apps at all: Settings → MCP & API can turn this off, or limit it to reading and drafts.
            </li>
            <li>
              <strong>What we never receive.</strong> Your conversation with the AI app. We only see the tool calls it makes
              to {N}.
            </li>
            <li>
              <strong>What we keep.</strong> For each connection: the app&apos;s name and the address it returns to after
              sign-in, the workspace, the member, the access it was given and when it was last used. Access tokens are
              stored only as one-way hashes. For each tool call: which tool, a shortened copy of what it was asked (long
              text cut, arguments named as keys or tokens removed, links cut to their address; nothing for a call we
              refused), the outcome and how long it took. We don&apos;t keep what {N} returned, except the result of a
              change, kept for up to 24 hours so that a retry doesn&apos;t repeat it. Changes
              an AI app makes, such as a scheduled post or a new automation, also appear in the workspace&apos;s audit log as made by the
              member through that app.
            </li>
            <li>
              <strong>Files.</strong> A file an AI app uploads, or imports from a public link, goes to the media library like
              any other upload. For a link, we first check the address and its file type, then our media storage provider
              fetches the file.
            </li>
            <li>
              <strong>Sending.</strong> An AI app can&apos;t send a direct message or a comment reply. It can prepare a
              draft, which a person sends from {N}. A member can also ask it to create or change a keyword automation, or
              to turn one on or off; {N} requires the AI app to fetch a preview first, and once an automation is on, it sends messages
              to the people who match, as one made in {N} does. An AI app set to always allow {N}&apos;s tools can confirm
              without asking the member.
            </li>
          </ul>
          <p>
            A member can disconnect an AI app at any time in Settings → MCP & API; owners and admins can disconnect
            anyone&apos;s, or all of them at once. It stops working on its next request. A connection also ends after 30
            days without use, and after 180 days in any case. Revoking an API key in Settings → MCP & API stops it at once.
          </p>
        </>
      ),
    },
    {
      id: "google-user-data",
      title: "Google user data",
      body: (
        <>
          <p>We receive data from Google&apos;s APIs in three cases:</p>
          <ul>
            <li>
              <strong>Google sign-in</strong> (through Clerk): your name, email address and profile photo, used only to
              create and sign in to your account.
            </li>
            <li>
              <strong>Google Sheets sync</strong>, if a business connects it: the email address of the Google account it
              connects, and access to only the spreadsheets {N} creates or that the business picks (Google&apos;s{" "}
              <code>drive.file</code> permission). We use it only to add the business&apos;s new leads as rows to its
              chosen sheet. We can&apos;t see the rest of its Google Drive.
            </li>
            <li>
              <strong>YouTube</strong>, if a business connects a channel. {N} uses YouTube API Services, with the
              permissions Google calls <code>youtube.force-ssl</code> and <code>yt-analytics.readonly</code>. We receive
              and store the channel&apos;s ID, name, handle and picture, a token that lets {N} act for the channel (stored
              encrypted), the title, picture and link of the channel&apos;s recent videos, and the IDs and processing status
              of the videos {N} uploads. We use them to upload, schedule, update and delete the videos the business asks
              for, with the title, description, tags, category, visibility, the thumbnail image if it chooses one,
              and the &quot;made for kids&quot; and altered-content answers it gives. A video posted only to YouTube goes from the business&apos;s browser
              straight to YouTube and isn&apos;t stored by us; a video posted to YouTube and other platforms, or one an AI
              app prepared for a person to approve, is kept in our media storage like any other post. To show how they do, we read each video&apos;s views, likes, comment
              count, shares, watch time and average view duration, how long people kept watching, and YouTube&apos;s
              summary of its audience: where views came from (including the search words that led to the video), the
              countries, devices, age groups and genders of its viewers, and how many views came from subscribers. We
              also read the channel&apos;s subscriber count and how many subscribers it gained and lost each day. These
              are totals and percentages only: we don&apos;t learn who the viewers or subscribers are.
              We read the comments on the channel&apos;s videos (the text, the commenter&apos;s public name and channel ID,
              and the like count) so the business can read, reply to, hide and delete them in {N}. Our AI sorts them, for
              example into questions and complaints, to point out the ones that need a reply, and drafts a reply when someone at the business asks for one. Nothing replies to a
              YouTube comment unless someone at the business sends it. If an upload is interrupted, we check the titles and
              times of the channel&apos;s latest uploads so the same video isn&apos;t posted twice. At least every 30 days
              we ask YouTube again for the channel, video and comment details we store, update them, and delete what is no
              longer on YouTube. What we can&apos;t check again within 30 days is deleted. We keep the channel&apos;s own past
              figures, such as views per day, so the business can compare over time. We don&apos;t give YouTube data to AI
              apps the business connects, or to its API keys and webhooks.
            </li>
          </ul>
          <p>
            By connecting a YouTube channel you agree to the{" "}
            <a href="https://www.youtube.com/t/terms" rel="noopener noreferrer">
              YouTube Terms of Service
            </a>
            , and Google handles your data under the{" "}
            <a href="https://policies.google.com/privacy" rel="noopener noreferrer">
              Google Privacy Policy
            </a>
            . Disconnecting the channel in {N} revokes our access with Google and deletes the token at once, and
            everything else we stored for it is deleted within 7 days, unless you reconnect the channel first. You can also
            remove {N}&apos;s access at any time on Google&apos;s{" "}
            <a href="https://myaccount.google.com/permissions" rel="noopener noreferrer">
              third-party connections page
            </a>
            ; we then delete what we stored for the channel within 30 days, unless you reconnect it. {N} doesn&apos;t place cookies or similar technology on your device to collect YouTube data.
          </p>
          <p>
            {N}&apos;s use and transfer to any other app of information received from Google APIs will adhere to the{" "}
            <a href="https://developers.google.com/terms/api-services-user-data-policy" rel="noopener noreferrer">
              Google API Services User Data Policy
            </a>
            , including the Limited Use requirements. We don&apos;t use Google user data for advertising, don&apos;t sell
            it, don&apos;t use it to train AI models, and people at {N} read it only with your permission, for security, or
            when the law requires. You can disconnect Google at any time in {N}, or remove {N}&apos;s access in your Google
            Account&apos;s security settings.
          </p>
        </>
      ),
    },
    {
      id: "sharing",
      title: "Who we share it with",
      body: (
        <>
          <p>
            <strong>Meta.</strong> Your replies, automated messages and posts go to Instagram, Facebook and WhatsApp through
            Meta&apos;s official APIs.
          </p>
          <p>
            <strong>Google (YouTube).</strong> If you connect a YouTube channel, the videos you post there and their
            details, and your replies to comments and your choices to hide or delete them, go to YouTube through
            Google&apos;s official API.
          </p>
          <p>
            <strong>Telegram.</strong> If you connect a Telegram account, your replies and automated messages go to Telegram
            through its official Bot API.
          </p>
          <p>
            <strong>Our subprocessors</strong>, the service providers that process data for us, only to run {N}. The list is
            kept on our <Link href="/subprocessors">subprocessors page</Link>, which is the up-to-date version:
          </p>
          <SubprocessorTable />
          <p>
            Browser push services (for example Google, Apple, Mozilla and Microsoft) deliver the notifications you turn on,
            encrypted so only your device can read them. Once paid plans open, Dodo Payments handles payments as merchant of record, under its own privacy policy.
          </p>
          <p>
            <strong>Tools a business connects.</strong> A business can connect its own accounts with other services. We then
            send them what the business sets up, on its instructions, and their own terms and privacy policies apply:
          </p>
          <ScrollBox label="Tools a business connects">
            <table>
              <thead>
                <tr>
                  <th scope="col">Service</th>
                  <th scope="col">What it&apos;s for</th>
                  <th scope="col">Data involved</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>Razorpay (the business&apos;s own account)</td>
                  <td>Payment links and UPI for the business&apos;s orders, and refunds</td>
                  <td>The customer&apos;s name and phone number, the order number and amount</td>
                </tr>
                <tr>
                  <td>Shopify (the business&apos;s own store, with our Shopify app listing)</td>
                  <td>Brings the store&apos;s products into the catalogue</td>
                  <td>We only read products; we send no customer data to Shopify</td>
                </tr>
                <tr>
                  <td>Google Sheets (the business&apos;s own Google account)</td>
                  <td>Adds new leads to a spreadsheet</td>
                  <td>The lead fields the business chooses, such as name, phone, email and source</td>
                </tr>
                <tr>
                  <td>Zapier, the public API and webhooks (on the business&apos;s instructions)</td>
                  <td>Sends events to the business&apos;s other tools</td>
                  <td>The events and fields the business subscribes to, such as new contacts and messages</td>
                </tr>
              </tbody>
            </table>
          </ScrollBox>
          <p>
            <strong>When the law requires it.</strong> We may disclose data when the law requires it, or to protect the
            rights, safety or property of our users, the public or {N}.
          </p>
          <p>
            <strong>If the business changes hands.</strong> If {N} is sold or merged, personal data may pass to the new
            owner, who must keep protecting it as this policy describes. We&apos;ll tell you before that happens.
          </p>
        </>
      ),
    },
    {
      id: "transfers",
      title: "Where your data goes",
      body: (
        <>
          <p>
            We are in India. The website, the app, our API, database, background jobs and backups run on AWS in
            Mumbai. Some of our subprocessors process data in other countries, mainly the United
            States, and AWS may process some AI requests in other Asia Pacific regions. Each one&apos;s location is on the{" "}
            <Link href="/subprocessors">subprocessors page</Link>.
          </p>
          <ul>
            <li>
              <strong>From the EEA and the UK</strong>, where the destination has no adequacy decision, we rely
              on the European Commission&apos;s Standard Contractual Clauses (and the UK Addendum to them): in our{" "}
              <Link href="/dpa#transfers">Data Processing Agreement</Link> with business customers, and in our
              subprocessors&apos; data processing terms. You can ask us for a copy at {email}.
            </li>
            <li>
              <strong>From India</strong>, we transfer data outside India only as the DPDP Act allows.
            </li>
          </ul>
        </>
      ),
    },
    {
      id: "retention",
      title: "How long we keep it",
      body: (
        <>
          <ScrollBox label="How long we keep each kind of data">
            <table>
              <thead>
                <tr>
                  <th scope="col">Data</th>
                  <th scope="col">How long</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>Your user account (name, email, profile photo)</td>
                  <td>
                    While your account exists. When it is deleted, the workspaces only you own are deleted too (see below).
                  </td>
                </tr>
                <tr>
                  <td>A scrambled form (a hash) of the email of an owner who started a free trial, not stored with your name or account</td>
                  <td>3 years from the trial, even if you delete your account, so each email gets the trial once</td>
                </tr>
                <tr>
                  <td>
                    A workspace&apos;s data: conversations, comments, contacts, consent records, orders, knowledge,
                    automations, posts, media and settings
                  </td>
                  <td>While the workspace exists. Removed within 24 hours of deleting the workspace.</td>
                </tr>
                <tr>
                  <td>
                    A connected account&apos;s data: its conversations, messages, contacts, comments, posts, automations and
                    message files
                  </td>
                  <td>
                    Until the business deletes that account&apos;s data, then permanently removed 15 days later (a YouTube channel&apos;s: within 7 days of
                    disconnecting or deleting it) unless the business reconnects the account first. When Meta asks us to delete it, within 24 hours, usually within
                    minutes.
                  </td>
                </tr>
                <tr>
                  <td>YouTube channel, video and comment details</td>
                  <td>
                    Checked with YouTube again at least every 30 days and updated, or deleted if they are gone from YouTube or
                    can&apos;t be checked. The channel&apos;s own past figures are kept while it is connected.
                  </td>
                </tr>
                <tr>
                  <td>A disconnected account&apos;s access token</td>
                  <td>Deleted at once when the account is disconnected</td>
                </tr>
                <tr>
                  <td>Messages on the Free plan (including after a paid plan ends)</td>
                  <td>90 days, then deleted with their analysis. Conversations left with no messages are deleted too.</td>
                </tr>
                <tr>
                  <td>Messages on Creator, Business and Agency</td>
                  <td>While the workspace exists</td>
                </tr>
                <tr>
                  <td>The raw events Meta sends us</td>
                  <td>30 days</td>
                </tr>
                <tr>
                  <td>Logs of what we sent to webhooks and Google Sheets</td>
                  <td>30 days</td>
                </tr>
                <tr>
                  <td>Notifications</td>
                  <td>90 days</td>
                </tr>
                <tr>
                  <td>Ask {N} conversations</td>
                  <td>180 days after they finish, or within 30 days when the answer used a YouTube post or its comments</td>
                </tr>
                <tr>
                  <td>Records of AI app tool calls (MCP)</td>
                  <td>90 days</td>
                </tr>
                <tr>
                  <td>AI app connections (MCP)</td>
                  <td>
                    Until disconnected or ended, then 90 days. Sign-in codes and expired tokens are deleted within a day.
                  </td>
                </tr>
                <tr>
                  <td>Records of AI credit use</td>
                  <td>13 months</td>
                </tr>
                <tr>
                  <td>Records of background jobs</td>
                  <td>30 days</td>
                </tr>
                <tr>
                  <td>Server logs (IP addresses and request details)</td>
                  <td>
                    Until newer logs replace them: each service keeps at most 5 files of 10 MB, so there&apos;s no fixed
                    number of days, and a busy service keeps them for less time.
                  </td>
                </tr>
                <tr>
                  <td>Database backups</td>
                  <td>Nightly copies: the last 7 days and the last 4 Sundays, never more than 30 days, then deleted.</td>
                </tr>
                <tr>
                  <td>Records of data deletion requests (a confirmation code, the Meta account ID and the status)</td>
                  <td>No set end date yet. We keep them so the status page keeps working, and they hold no messages.</td>
                </tr>
              </tbody>
            </table>
          </ScrollBox>
          <p>
            Deleted data can remain in our database backups until those backups expire, at most 30 days later. Daily jobs
            remove data when its period ends. Once paid plans open, Dodo Payments keeps payment records for as long as the
            law requires.
          </p>
        </>
      ),
    },
    {
      id: "deleting",
      title: "Deleting your data",
      body: (
        <>
          <ul>
            <li>
              <strong>Delete your workspace</strong> (Settings → Workspace; owners only). Everything stops at once: access
              tokens are destroyed, accounts are disconnected, automations are paused, and scheduled messages and posts are
              cancelled. An active subscription is cancelled, and the workspace&apos;s data, including uploaded media, is
              permanently removed within 24 hours. If your {N} user account is deleted, the workspaces only you own are
              deleted the same way.
            </li>
            <li>
              <strong>Disconnect an account</strong> (Connections). Its access token is deleted at once and no new
              messages or comments arrive for it. What was already stored stays in the workspace until you delete it; a
              YouTube channel&apos;s data is deleted within 7 days.
            </li>
            <li>
              <strong>Delete an account&apos;s data</strong> (Connections, owners and admins: Delete account and
              data, in the account&apos;s menu). The account is disconnected at once, then everything
              stored for it is permanently deleted 15 days later (within 7 days for a YouTube channel): its conversations and messages with their AI analysis
              and suggested replies, its contacts, its comments, its posts and their statistics, the automations and
              scheduled messages and posts for it, the photos and files received or sent in its messages, and the account
              itself. Reconnecting the account before then cancels the deletion and keeps its data. The
              workspace&apos;s knowledge base, settings, members and billing, and its other accounts, are kept.
            </li>
            <li>
              <strong>Remove {N} from Instagram or Facebook.</strong> Removing {N} in your Instagram or Facebook settings
              disconnects the account. If you also ask for your data to be deleted, Meta sends us your request: we
              disconnect every account connected with your login, in every workspace, and delete each one&apos;s data as
              described above, within 24 hours rather than after 15 days, along with the raw events Meta sent us for it. You get a confirmation code you can check on
              our <Link href="/data-deletion">data deletion page</Link>; it shows the request as completed once every
              account&apos;s data is gone.
            </li>
            <li>
              <strong>Email us</strong> at {mail}. Anyone can ask, including customers of a business that uses {N}. We may
              need to confirm who you are, and for customers&apos; data we work with the business it belongs to.
            </li>
          </ul>
        </>
      ),
    },
    {
      id: "your-rights",
      title: "Your rights",
      body: (
        <>
          <h3>Everyone</h3>
          <p>Wherever you live, you can ask us to:</p>
          <ul>
            <li>tell you what personal data we hold about you and give you a copy;</li>
            <li>correct it or delete it;</li>
            <li>stop using it for something you object to.</li>
          </ul>
          <p>
            Email {mail} from the email address of your {N} account, or tell us the Instagram username, Facebook name or
            WhatsApp number you messaged a business from, so we can find your data and confirm it&apos;s yours. Your
            account settings also let you correct your details and delete your data yourself. If your data reached us through
            a business&apos;s account, we pass your request to that business and help it respond. We never charge for a
            request and never treat you worse for making one.
          </p>

          <h3>EEA and UK (GDPR)</h3>
          <p>If the GDPR or the UK GDPR applies, you have the right to:</p>
          <ul>
            <li>access your personal data (Article 15) and have it corrected (Article 16) or erased (Article 17);</li>
            <li>restrict how we use it (Article 18);</li>
            <li>receive the data you gave us in a portable format (Article 20);</li>
            <li>object to processing based on our legitimate interests (Article 21);</li>
            <li>withdraw consent at any time, where we rely on it, without affecting what came before;</li>
            <li>
              not be subject to a decision based solely on automated processing that has legal or similarly significant
              effects (Article 22); we don&apos;t make such decisions;
            </li>
            <li>
              complain to a data protection authority, in particular where you live or work (Article 77). In the UK, that is
              the Information Commissioner&apos;s Office.
            </li>
          </ul>
          <p>We answer within one month, which the law lets us extend by two more months for complex requests.</p>

          <h3>California (CCPA/CPRA)</h3>
          <ul>
            <li>
              In the last 12 months we have collected the categories of personal information described in{" "}
              <a href="#what-we-collect">What we collect</a>: identifiers (such as name, email, username and IP address),
              customer records, commercial information (your plan), internet activity (request and error logs) and the
              content of messages, for the purposes in <a href="#how-we-use-it">How we use it</a>.
            </li>
            <li>
              <strong>We don&apos;t sell or share personal information</strong>, as the CCPA defines those words, and
              haven&apos;t done so in the last 12 months. We don&apos;t knowingly sell or share the personal information of
              anyone under 16.
            </li>
            <li>
              We honour <strong>Global Privacy Control</strong>: if your browser sends it, we treat it as a request to opt
              out of sale and sharing. Because we do neither, nothing changes for you.
            </li>
            <li>
              You can ask to know, delete and correct your personal information. You can use an authorised agent; we may
              ask them for proof. We won&apos;t discriminate against you for using these rights.
            </li>
          </ul>

          <h3>India (DPDP Act)</h3>
          <p>Under the DPDP Act, you can ask us to:</p>
          <ul>
            <li>give you a summary of the personal data we hold about you and how we process it;</li>
            <li>correct, complete or update it;</li>
            <li>erase it;</li>
            <li>
              stop processing that relies on your consent, by withdrawing it, as easily as you gave it: email us at any
              time, or tell the business you no longer want its marketing messages;
            </li>
            <li>let someone you nominate exercise these rights if you die or can&apos;t act yourself;</li>
            <li>address a grievance about how we handle your data.</li>
          </ul>
          <h3>Grievances</h3>
          <p>
            Write to our Grievance Officer at {mail} with &quot;Grievance&quot; in the subject. We acknowledge it and answer
            within {grievanceDays(LEGAL)} days. If you aren&apos;t satisfied with our answer, you can complain to the Data
            Protection Board of India, or to the data protection authority where you live.
          </p>
        </>
      ),
    },
    {
      id: "cookies",
      title: "Cookies and local storage",
      body: (
        <p>
          We only use cookies and browser storage that {N} needs to work: Clerk&apos;s sign-in cookies, a theme cookie, and
          a few view preferences and the website chat&apos;s visitor ID in local storage. We don&apos;t use advertising or
          tracking cookies, so there is no cookie banner. On the public website we count visits with Umami, which sets no
          cookie: it records the page, the referring site, the browser and device type and the country (from the IP
          address, which isn&apos;t kept), so we can see which pages people read. If you came from a link with campaign tags (such as{" "}
          <code>utm_source=linkedin</code>), the sign-up link carries them and we save them with your new account, so we can
          see which posts bring sign-ups; nothing is stored in your browser for this. In the signed-in app, PostHog records how
          the app is used and what fails (see <a href="#what-we-collect">What we collect</a>); it keeps its state in
          memory only, so it sets no cookie and stores nothing in your browser. Every item, what it&apos;s for and how long
          it lasts is on our <Link href="/cookies">cookies page</Link>.
        </p>
      ),
    },
    {
      id: "security",
      title: "Security and breaches",
      body: (
        <>
          <p>
            Connections to {N} are encrypted with HTTPS. Instagram, Facebook and WhatsApp connect through Meta&apos;s
            official APIs, access tokens and payment keys are stored encrypted, and every workspace&apos;s data is kept
            separate from every other workspace. Only the people who run {N} can reach our production systems. Annex 2 of
            our <Link href="/dpa#annex-2">Data Processing Agreement</Link> lists our security measures.
          </p>
          <p>
            No system is perfectly secure. If a breach affects your personal data, we&apos;ll tell you without delay what
            happened, what it may mean for you, what we&apos;re doing about it and what you can do, and we&apos;ll report it
            to the Data Protection Board of India and other authorities as the law requires. When a breach affects a
            business&apos;s customers, we tell the business without undue delay, and within 72 hours, so it can tell them.
          </p>
        </>
      ),
    },
    {
      id: "children",
      title: "Children",
      body: (
        <p>
          {N} is a tool for businesses and creators. Accounts are for people who are 18 or older, and we don&apos;t
          knowingly collect children&apos;s data for our own purposes. If you think a child has created an account, email{" "}
          {mail} and we&apos;ll delete it. A business&apos;s customers or a creator&apos;s followers may include children;
          the business or creator is responsible for that data, and we never use it to track or target anyone with
          advertising.
        </p>
      ),
    },
    {
      id: "changes",
      title: "Changes to this policy",
      body: (
        <p>
          When we change this policy we update the date at the top. If a change is significant, we&apos;ll tell you by email
          or in the app before it takes effect.
        </p>
      ),
    },
    {
      id: "contact",
      title: "Contact us",
      body: (
        <>
          <p>
            For privacy questions, requests or grievances, email {mail}. More ways to reach us are on our{" "}
            <Link href="/contact">contact page</Link>.
          </p>
          <LegalFacts />
        </>
      ),
    },
  ];
}

export default function PrivacyPage() {
  return (
    <LegalPage
      document="privacy"
      sections={sections()}
      summary={
        <>
          <p>
            {N} is an inbox and automation tool for businesses and creators on Instagram, Facebook, WhatsApp, Telegram and
            website chat. To do that, we handle your account data, and the messages, comments and profiles that Meta,
            Telegram and your website send us when people contact you. For your account data we are the controller; for your customers&apos;
            and followers&apos; data, you are, and we process it for you.
          </p>
          <p>
            We use it only to run {N}.{" "}
            <strong>
              We never sell it, never use it for ads, and never ask for your Instagram or Facebook password.
            </strong>{" "}
            You can delete your workspace at any time, and its data is removed within 24 hours.
          </p>
        </>
      }
    />
  );
}
