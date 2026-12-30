import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { SocialAccount } from "@/lib/api/types";
import { DEFAULT_YOUTUBE_OPTIONS, type YouTubeOptions } from "@/lib/publishing/rules";
import type { ScheduledPost, ScheduledPostDraft } from "@/lib/publishing/types";
import type { Uploader } from "@/lib/youtube/upload";
import { account, billingState, json, planList, problem, renderWithApi, workspace, type Call } from "@/test/api";
import { hashtagGroup, postAsset, scheduledPost, target } from "@/test/composer-fixtures";

import { PostComposer } from "./PostComposer";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useParams: () => ({ slug: "maple", id: "sp1" }),
  useSearchParams: () => new URLSearchParams(""),
  usePathname: () => "/w/maple/schedule/sp1",
}));

const toast = vi.hoisted(() => Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const maple = account({ id: "a1", username: "maple.bakery", capabilities: ["publish"] });
const channel = account({ id: "y1", platform: "youtube", username: "maplebakery", display_name: "Maple Bakery", capabilities: ["publish"] });
const youtubeOn = { ...workspace, features: ["youtube" as const] };
const inTwoDays = () => new Date(Math.ceil((Date.now() + 2 * 86_400_000) / 3_600_000) * 3_600_000).toISOString();
const answered: YouTubeOptions = { ...DEFAULT_YOUTUBE_OPTIONS, title: "Sourdough at dawn", made_for_kids: false, synthetic_media: false };

function renderComposer({
  initial,
  accounts = [maple, channel],
  features = true,
  uploader,
  handlers = {},
}: {
  initial: ScheduledPost;
  accounts?: SocialAccount[];
  features?: boolean;
  uploader?: Uploader;
  handlers?: Record<string, (call: Call) => Response>;
}) {
  const state = { current: initial };
  const view = renderWithApi(<PostComposer id={initial.id} youtubeUploader={uploader} />, {
    ws: features ? youtubeOn : workspace,
    handlers: {
      "GET /v1/w/:wid/scheduled-posts/:id": () => json(state.current),
      "PUT /v1/w/:wid/scheduled-posts/:id": (call) => {
        const body = call.body as ScheduledPostDraft;
        state.current = {
          ...state.current,
          caption: body.caption,
          publish_at: body.publish_at ?? null,
          targets: (body.targets ?? []).map((item) =>
            target({ social_account_id: item.social_account_id, options: (item as { options?: YouTubeOptions | null }).options ?? null } as never),
          ),
        };
        return json(state.current);
      },
      "GET /v1/w/:wid/social-accounts": () => json({ items: accounts }),
      "GET /v1/w/:wid/hashtag-groups": () => json({ items: [hashtagGroup()] }),
      "GET /v1/w/:wid/posts": () => json({ items: [], next_cursor: null }),
      "GET /v1/w/:wid/billing": () => json(billingState({ plan: "free", status: "free" })),
      "GET /v1/billing/plans": () => json(planList()),
      ...handlers,
    },
  });
  return { ...view, state };
}

const youtubeDraft = (options: YouTubeOptions = DEFAULT_YOUTUBE_OPTIONS, overrides: Partial<ScheduledPost> = {}) =>
  scheduledPost({ publish_at: inTwoDays(), targets: [target({ social_account_id: "y1", options } as never)], ...overrides });

describe("PostComposer with YouTube (C-195)", () => {
  // jsdom can't make object URLs for the test's File; the preview only needs a string.
  beforeEach(() => {
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:preview");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
  });

  it("offers no YouTube channel while the workspace's switch is off", async () => {
    renderComposer({ initial: scheduledPost(), features: false });
    expect(await screen.findByRole("button", { name: /@maple\.bakery/ })).toBeInTheDocument();
    expect(screen.queryByTestId("youtube-tag")).not.toBeInTheDocument();
  });

  it("shows the channel with a YouTube tag, and choosing it alone opens the YouTube box and Description", async () => {
    const user = userEvent.setup();
    const { calls } = renderComposer({ initial: scheduledPost() });
    expect(await screen.findByTestId("youtube-tag")).toHaveTextContent("YouTube");
    await user.click(screen.getByRole("button", { name: /@maplebakery/ }));
    expect(await screen.findByRole("region", { name: "YouTube" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Description" })).toBeInTheDocument();
    expect(screen.getByTestId("youtube-dropzone")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Add from device/ })).not.toBeInTheDocument();
    expect(screen.getByTestId("youtube-route")).toHaveTextContent("straight from your computer to YouTube");
    // Until the title and both answers are in, the channel saves without options (the API needs them complete).
    await waitFor(() => expect(calls.some((call) => call.method === "PUT")).toBe(true));
    const put = calls.filter((call) => call.method === "PUT").at(-1)!.body as { targets: { options: YouTubeOptions | null }[] };
    expect(put.targets[0]).toMatchObject({ social_account_id: "y1", options: null });
  });

  it("saves the options once the title and both answers are in", async () => {
    const user = userEvent.setup();
    const { calls } = renderComposer({ initial: youtubeDraft() });
    const section = await screen.findByRole("region", { name: "YouTube" });
    // Public and notify subscribers are on by default; made for kids has no default.
    expect(within(section).getByRole("radio", { name: "Public" })).toHaveAttribute("aria-checked", "true");
    await user.type(within(section).getByRole("textbox", { name: "Title" }), "Sourdough at dawn");
    await user.click(within(within(section).getByRole("group", { name: "Is this video made for kids?" })).getByRole("radio", { name: "No" }));
    await user.click(within(within(section).getByRole("group", { name: /realistic AI-made/ })).getByRole("radio", { name: "No" }));
    await waitFor(
      () => {
        const put = calls.filter((call) => call.method === "PUT").at(-1)?.body as { targets: { options: YouTubeOptions | null }[] } | undefined;
        expect(put?.targets[0].options).toMatchObject({
          title: "Sourdough at dawn",
          privacy: "public",
          made_for_kids: false,
          synthetic_media: false,
          notify_subscribers: true,
        });
      },
      { timeout: 3000 },
    );
  });

  it("uses the media tray when the post goes to Instagram too", async () => {
    renderComposer({
      initial: scheduledPost({ targets: [target({ social_account_id: "a1" }), target({ social_account_id: "y1", options: answered } as never)] }),
    });
    expect(await screen.findByTestId("youtube-route")).toHaveTextContent("the video is stored once and sent to each");
    expect(screen.queryByTestId("youtube-dropzone")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Add from device/ })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Caption" })).toBeInTheDocument();
  });

  it("shows a video an AI app put in the media library, ready to play (C-247)", async () => {
    const { container } = renderComposer({
      initial: youtubeDraft(answered, {
        assets: [postAsset({ id: "m1", resource_type: "video", url: "https://res.cloudinary.com/x/dawn.mp4" })],
      }),
    });
    expect(await screen.findByTestId("youtube-route")).toHaveTextContent("the video is in your media library");
    expect(screen.queryByTestId("youtube-dropzone")).not.toBeInTheDocument();
    const video = container.querySelector("article video");
    expect(video).toHaveAttribute("src", "https://res.cloudinary.com/x/dawn.mp4");
    expect(video).toHaveAttribute("controls");
    expect(screen.getByRole("button", { name: "Schedule" })).toBeEnabled();
  });

  it("blocks scheduling until the title, made for kids and the AI question are answered", async () => {
    renderComposer({ initial: youtubeDraft() });
    expect(await screen.findByText("Add a title for YouTube.")).toBeInTheDocument();
    expect(screen.getByText("Say whether the video is made for kids.")).toBeInTheDocument();
    expect(screen.getByText("Say whether the video has realistic AI-made or altered content.")).toBeInTheDocument();
    expect(screen.getByText("Add the video for YouTube.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Schedule" })).toBeDisabled();
  });

  it("saves, opens the upload, sends the file to YouTube and confirms it", async () => {
    const user = userEvent.setup();
    const uploader = vi.fn<Uploader>(async ({ onProgress }) => {
      onProgress?.(10, 10);
      return "vid123";
    });
    const scheduled = youtubeDraft(answered, {
      status: "scheduled",
      targets: [
        target({
          social_account_id: "y1",
          options: answered,
          youtube: { route: "direct", state: "scheduled", video_id: "vid123", upload_expires_at: null, url: null },
        } as never),
      ],
    });
    const { calls } = renderComposer({
      initial: youtubeDraft(answered),
      uploader,
      handlers: {
        "POST /v1/w/:wid/scheduled-posts/:id/youtube-upload": () =>
          json({ target_id: "y1", upload_url: "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=x", chunk_bytes: 8388608, expires_at: inTwoDays() }),
        "POST /v1/w/:wid/scheduled-posts/:id/youtube-upload/complete": () => json(scheduled),
      },
    });
    await user.upload(await screen.findByLabelText("Choose a video for YouTube"), new File(["0123456789"], "dawn.mp4", { type: "video/mp4" }));
    expect(screen.getByTestId("youtube-file-name")).toHaveTextContent("dawn.mp4");
    await user.click(screen.getByRole("button", { name: "Schedule" }));

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith(expect.stringContaining("Scheduled on YouTube")));
    expect(uploader).toHaveBeenCalledWith(
      expect.objectContaining({ uploadUrl: "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=x", chunkBytes: 8388608 }),
    );
    const start = calls.find((call) => call.method === "POST" && call.path.endsWith("/youtube-upload"));
    expect(start?.body).toMatchObject({ target_id: "y1", file_size: 10, content_type: "video/mp4", file_name: "dawn.mp4" });
    const complete = calls.find((call) => call.path.endsWith("/youtube-upload/complete"));
    expect(complete?.body).toEqual({ target_id: "y1", video_id: "vid123" });
    expect(await screen.findByTestId("youtube-banner")).toHaveTextContent("Scheduled on YouTube");
  });

  it("sends the video to each channel, and Try again only to the one still without it (C-238)", async () => {
    const user = userEvent.setup();
    const uploader = vi.fn<Uploader>(async ({ uploadUrl }) => `vid-${uploadUrl.at(-1)}`);
    const withVideo = (id: string, video: string | null) =>
      target({
        social_account_id: id,
        options: answered,
        youtube: { route: "direct", state: video ? "scheduled" : "waiting", video_id: video, upload_expires_at: null, url: null },
      } as never);
    let refuseSecond = true;
    const { calls, state } = renderComposer({
      initial: youtubeDraft(answered, { targets: [withVideo("y1", null), withVideo("y2", null)] }),
      accounts: [channel, account({ ...channel, id: "y2", username: "maplecafe", display_name: "Maple Cafe" })],
      uploader,
      handlers: {
        // Saving keeps the videos the channels already have.
        "PUT /v1/w/:wid/scheduled-posts/:id": () => json(state.current),
        "POST /v1/w/:wid/scheduled-posts/:id/youtube-upload": (call) => {
          const id = (call.body as { target_id: string }).target_id;
          if (id === "y2" && refuseSecond) {
            refuseSecond = false;
            return problem(503, "platform_unavailable", "YouTube didn't answer. Try again.");
          }
          return json({ target_id: id, upload_url: `https://www.googleapis.com/upload/${id}`, chunk_bytes: 8388608, expires_at: inTwoDays() });
        },
        "POST /v1/w/:wid/scheduled-posts/:id/youtube-upload/complete": (call) => {
          const { target_id, video_id } = call.body as { target_id: string; video_id: string };
          const targets = state.current.targets.map((item) => (item.social_account_id === target_id ? withVideo(target_id, video_id) : item));
          state.current = { ...state.current, targets, status: target_id === "y2" ? "scheduled" : "draft" };
          return json(state.current);
        },
      },
    });
    await user.upload(await screen.findByLabelText("Choose a video for YouTube"), new File(["0123456789"], "dawn.mp4", { type: "video/mp4" }));
    await user.click(screen.getByRole("button", { name: "Schedule" }));
    await user.click(await screen.findByRole("button", { name: "Try again" }));

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith(expect.stringContaining("Scheduled on YouTube")));
    const completed = calls.filter((call) => call.path.endsWith("/youtube-upload/complete")).map((call) => (call.body as { target_id: string }).target_id);
    expect(completed).toEqual(["y1", "y2"]);
  });

  it("shows YouTube's daily limit in the YouTube box", async () => {
    const user = userEvent.setup();
    const uploader = vi.fn<Uploader>(async () => "never");
    renderComposer({
      initial: youtubeDraft(answered),
      uploader,
      handlers: {
        "POST /v1/w/:wid/scheduled-posts/:id/youtube-upload": () =>
          problem(429, "rate_limited", "YouTube's daily upload limit is reached, try after 1:30 PM IST."),
      },
    });
    await user.upload(await screen.findByLabelText("Choose a video for YouTube"), new File(["01"], "dawn.mp4", { type: "video/mp4" }));
    await user.click(screen.getByRole("button", { name: "Schedule" }));
    expect(await screen.findByText("YouTube's daily upload limit is reached, try after 1:30 PM IST.")).toBeInTheDocument();
    expect(uploader).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: /Try again/ })).toBeInTheDocument();
  });
});
