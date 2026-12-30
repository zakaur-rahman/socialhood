"use client";

import { PAGE_TITLE } from "@/styles/tokens";
import { useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Check, Copy, EllipsisVertical, Pencil, RotateCw, Send, Trash2, Undo2 } from "lucide-react";
import type { Route } from "next";
import { useRouter } from "next/navigation";
import { useCallback, useMemo, useState } from "react";
import { toast } from "sonner";

import type { ScheduleValue } from "@/components/inbox/ScheduleFields";
import { LEAVE_WARNING } from "@/components/settings/SaveBar";
import { BackLink, STICKY_PAGE_HEADER } from "@/components/shell/PageFrame";
import { BOTTOM_BAR, reserveBottomBar } from "@/components/shell/sticky-bar";
import { ErrorState } from "@/components/states/ErrorState";
import { NotFoundState } from "@/components/states/NotFoundState";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DisabledReason } from "@/components/ui/disabled-reason";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { ApiError, isNotFound, isPlanLimitError, toApiError } from "@/lib/api/errors";
import { useSocialAccounts, useWorkspace } from "@/lib/api/queries";
import {
  composerKeys,
  useComposerDelete,
  useComposerDuplicate,
  useComposerHashtagGroups,
  useComposerPostingSlots,
  useComposerPost,
  useComposerPublishNow,
  useComposerQueue,
  useComposerSchedule,
  useComposerUnschedule,
  useCompleteYouTubeUpload,
  useSaveComposerPost,
  useStartYouTubeUpload,
} from "@/lib/api/queries/scheduledPosts";
import type { MediaAsset } from "@/lib/api/types";
import { errorMessage, youtubeCopy } from "@/lib/copy";
import { itemsFromErrors, localChecklist, mergeChecklist } from "@/lib/publishing/checklist";
import { renderCrop, type Cropper } from "@/lib/publishing/crop";
import {
  assetLabel,
  captionLimit,
  checkPostFile,
  COVER_MAX_BYTES,
  DEFAULT_VIDEO_MAX_MB,
  DEFAULT_YOUTUBE_OPTIONS,
  deriveFormat,
  fromMediaAsset,
  fromPostAsset,
  handleOf,
  isEditable,
  pagesOnlyText,
  postFileKind,
  MAX_ASSETS,
  MIN_SCHEDULE_LEAD_MS,
  publishingAccounts,
  STATUS_LABEL,
  STATUS_TONE,
  youtubeRoute,
  type AssetInfo,
  type YouTubeOptions as YouTubeOptionValues,
} from "@/lib/publishing/rules";
import type { ChecklistItem, ScheduledPost } from "@/lib/publishing/types";
import { instagramAccountColors } from "@/lib/schedule/format";
import { toastError } from "@/lib/toast-error";
import { formatDayTime, toZonedInputs, zonedToDate } from "@/lib/tz";
import { useNow } from "@/lib/use-browser-state";
import { cn } from "@/lib/utils";
import { PERMISSION, useCan } from "@/lib/permissions";
import { useCurrentWorkspace } from "@/lib/workspace";
import { readVideoMeta, type Uploader as YouTubeUploader } from "@/lib/youtube/upload";

import { accountChipId, AccountPicker } from "./AccountPicker";
import { AutomationSection } from "./AutomationSection";
import { accountCaptionId, CAPTION_ID, CaptionEditor, FIRST_COMMENT_ID, FirstCommentEditor } from "./CaptionEditor";
import { CropDialog } from "./CropDialog";
import {
  COLLABORATORS_ID,
  EXTRAS_ID,
  extrasUnavailable,
  InstagramExtras,
  LOCATION_ID,
  pruneExtras,
  REEL_OPTIONS_ID,
} from "./InstagramExtras";
import { TagDialog } from "./TagDialog";
import { MediaLibraryDialog } from "./MediaLibraryDialog";
import { MEDIA_ADD_ID, mediaTileId, MediaTray, moveItem, type TrayEntry } from "./MediaTray";
import { PostChecklist } from "./PostChecklist";
import { PostPreview, type PreviewExtras } from "./PostPreview";
import { PostTypeSection } from "./PostTypeSection";
import { Section } from "./Section";
import { StatusBanner } from "./StatusBanner";
import { toRequest, usePostDraft, type Draft, type PostSaveStatus } from "./use-post-draft";
import { useMediaUploads, type Uploader } from "./use-media-uploads";
import { ComposerTools } from "./ComposerTools";
import { ApprovalPanel } from "./ApprovalPanel";
import { sharedFreeTime, WHEN_DATE_ID, WhenSection, type QueuePreview, type WhenMode } from "./WhenSection";
import { useYouTubeUpload, YOUTUBE_DROPZONE_ID, YouTubeDropzone } from "./YouTubeDropzone";
import { savedThumbnail, YOUTUBE_SECTION_ID, youtubeFieldId, YouTubeOptions } from "./YouTubeOptions";

export type ComposerDeps = {
  /** Tests pass fakes; the app uploads through the API and Cloudinary and crops on a canvas. */
  upload?: Uploader;
  cropper?: Cropper;
  /** The direct YouTube upload (C-195); tests pass a fake. */
  youtubeUploader?: YouTubeUploader;
};

const SENT_FOR_APPROVAL = "Sent for approval. An owner or admin will review it.";

export function scheduleHref(slug: string): Route {
  return `/w/${slug}/schedule` as Route;
}

export function composerHref(slug: string, id: string): Route {
  return `/w/${slug}/schedule/${id}` as Route;
}

/**
 * UX-SCR-13 (F-13): loads the post, then the composer. The composer remounts when the post moves
 * between editable (draft, scheduled) and read-only (publishing and after), so what shows is
 * always the stored post in read-only states and the user's draft while editing.
 */
export function PostComposer({
  id,
  initialWhen = "time",
  upload,
  cropper,
  youtubeUploader,
}: {
  id: string;
  /** ?when=queue: the Schedule page's Add to queue opens a new draft in queue mode. */
  initialWhen?: WhenMode;
} & ComposerDeps) {
  const workspace = useCurrentWorkspace();
  const post = useComposerPost(workspace.id, id);
  if (post.isPending) return <ComposerSkeleton />;
  if (post.isError) {
    if (isNotFound(post.error)) {
      return <NotFoundState thing="post" backHref={scheduleHref(workspace.slug)} backLabel="Back to Schedule" />;
    }
    return <ErrorState error={post.error} onRetry={() => void post.refetch()} />;
  }
  const phase = isEditable(post.data.status) ? "edit" : "view";
  return (
    <Composer
      key={`${id}-${phase}`}
      initial={post.data}
      initialWhen={initialWhen}
      upload={upload}
      cropper={cropper}
      youtubeUploader={youtubeUploader}
    />
  );
}

function ComposerSkeleton() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading" className="w-full p-4 md:p-6">
      <Skeleton className="h-8 w-40" />
      <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
        <div className="space-y-4 lg:max-w-[640px]">
          {[20, 36, 44, 24].map((height, index) => (
            <Skeleton key={index} className="w-full rounded-xl" style={{ height: `${height * 4}px` }} />
          ))}
        </div>
        <Skeleton className="h-[520px] rounded-xl" />
      </div>
    </div>
  );
}

const PLACEHOLDER_ASSET = (id: string): AssetInfo => ({
  id,
  resource_type: "image",
  url: "",
  thumbnail_url: null,
  width: null,
  height: null,
  duration_s: null,
  name: null,
});

function Composer({
  initial,
  initialWhen,
  upload,
  cropper = renderCrop,
  youtubeUploader,
}: { initial: ScheduledPost; initialWhen: WhenMode } & ComposerDeps) {
  const workspace = useCurrentWorkspace();
  const wid = workspace.id;
  const slug = workspace.slug;
  const timeZone = workspace.timezone;
  const router = useRouter();
  const queryClient = useQueryClient();
  const now = useNow(30_000);

  const server = useComposerPost(wid, initial.id).data ?? initial;
  const postId = initial.id;
  const accountsQuery = useSocialAccounts(wid);
  const allAccounts = useMemo(() => accountsQuery.data ?? [], [accountsQuery.data]);
  // YouTube channels show only with the workspace's youtube switch (C-195).
  const features = workspace.features;
  const igAccounts = useMemo(() => publishingAccounts(allAccounts, features ?? []), [allAccounts, features]);
  const platformOf = (accountId: string) => allAccounts.find((account) => account.id === accountId)?.platform;
  // Each account's identity colour, as Schedule gives it (one rule, in lib/schedule/format).
  const identities = useMemo(() => instagramAccountColors(allAccounts), [allAccounts]);
  const groupsQuery = useComposerHashtagGroups(wid);
  const groups = groupsQuery.data ?? [];

  // A scheduled post opens locked: nothing changes, and no time check runs, until Edit is pressed.
  const [unlocked, setUnlocked] = useState(false);
  // A post waiting for approval (GR-48) is edited like a scheduled one: Edit, then Update schedule.
  const locked = (server.status === "scheduled" || server.status === "pending_approval") && !unlocked;
  const { can } = useCan();
  const canApprove = can(PERMISSION.managePublishing);
  // GR-48: an agent's Schedule, Add to queue and Publish now send the post for approval.
  const workspaceQuery = useWorkspace(wid);
  const needsApproval = !canApprove && Boolean(workspaceQuery.data?.posts_need_approval);
  const editable = isEditable(server.status) && !locked;
  const isDraft = server.status === "draft";
  const { draft, update, flush, settle, reset, discard, status: saveStatus, error: saveError, dirty } = usePostDraft(wid, initial, {
    autosave: isDraft,
  });

  // Failures from the last rejected action (a 422), shown in the checklist until the next edit.
  const [actionErrors, setActionErrors] = useState<ChecklistItem[]>([]);
  // The Instagram options go with the post: a Story, a post without an Instagram account or one that
  // is no longer a single video can't carry them, and they are hidden then, so they are dropped
  // (FR-PUB-07). Before the accounts load nothing is dropped.
  const [localAssets, setLocalAssets] = useState<Record<string, AssetInfo>>({});
  const assetMap = useMemo(() => {
    const map: Record<string, AssetInfo> = { ...localAssets };
    for (const asset of [...initial.assets, ...server.assets]) {
      map[asset.id] = { ...fromPostAsset(asset), name: localAssets[asset.id]?.name ?? null };
    }
    return map;
  }, [initial.assets, localAssets, server.assets]);
  const change = useCallback(
    (patch: Partial<Draft> | ((current: Draft) => Partial<Draft>)) => {
      update((current) => {
        const changed = typeof patch === "function" ? patch(current) : patch;
        return { ...changed, ...pruneExtras({ ...current, ...changed }, allAccounts, assetMap) };
      });
      setActionErrors([]);
    },
    [update, allAccounts, assetMap],
  );

  // ---- media: what is known about each asset, uploads, crop, library
  // Photos picked in this session, so a crop reads the file instead of downloading it again.
  const [localFiles, setLocalFiles] = useState<Record<string, File>>({});
  const assets = assetMap;

  const remember = (list: MediaAsset[]) =>
    setLocalAssets((current) => {
      const next = { ...current };
      for (const asset of list) {
        const info = fromMediaAsset(asset);
        if (info) next[info.id] = info;
      }
      return next;
    });

  const uploads = useMediaUploads(wid, {
    upload,
    onUploaded: (asset, item) => {
      if (asset.resource_type !== "image" && asset.resource_type !== "video") return;
      remember([asset]);
      if (asset.resource_type === "image") setLocalFiles((current) => ({ ...current, [asset.id]: item.file }));
      change((current) => {
        if (item.replaces) {
          // A crop takes the photo's place; if the photo was removed meanwhile, the crop is dropped.
          return current.asset_ids.includes(item.replaces)
            ? { asset_ids: current.asset_ids.map((id) => (id === item.replaces ? asset.id : id)) }
            : {};
        }
        if (current.asset_ids.includes(asset.id)) return {};
        return { asset_ids: [...current.asset_ids, asset.id].slice(0, MAX_ASSETS) };
      });
    },
  });
  const newUploads = uploads.items.filter((item) => !item.replaces);
  // A Reel's cover image uploads on its own and sets the cover, not a post media item (FR-PUB-07).
  const coverUploads = useMediaUploads(wid, {
    upload,
    onUploaded: (asset) => {
      if (asset.resource_type !== "image") return;
      remember([asset]);
      change({ cover_asset_id: asset.id, cover_offset_ms: null });
    },
  });
  const [coverNotice, setCoverNotice] = useState<string | null>(null);
  const pickCover = (file: File) => {
    const kind = postFileKind(file);
    const extension = file.name.toLowerCase().split(".").pop() ?? "";
    if (kind !== "image" || !["jpg", "jpeg", "png"].includes(extension)) {
      setCoverNotice("Use a JPEG or PNG image for the cover.");
    } else if (file.size > COVER_MAX_BYTES) {
      setCoverNotice(`The cover image can be up to ${COVER_MAX_BYTES / (1024 * 1024)} MB.`);
    } else {
      setCoverNotice(null);
      coverUploads.add(file);
    }
  };
  // Tags on photos (FR-PUB-07): the tag tool for one photo at a time.
  const [tagId, setTagId] = useState<string | null>(null);
  const [fileNotice, setFileNotice] = useState<string | null>(null);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [cropId, setCropId] = useState<string | null>(null);

  const addFiles = (files: File[]) => {
    let room = MAX_ASSETS - draft.asset_ids.length - newUploads.length;
    const problems: string[] = [];
    for (const file of files) {
      const problem = checkPostFile(file, server.video_max_mb ?? DEFAULT_VIDEO_MAX_MB);
      if (problem) {
        problems.push(`${file.name}: ${problem}`);
        continue;
      }
      if (room <= 0) {
        problems.push(`A post can have up to ${MAX_ASSETS} photos and videos.`);
        break;
      }
      uploads.add(file);
      room -= 1;
    }
    setFileNotice(problems.length ? problems.join(" ") : null);
  };

  const addFromLibrary = (picked: MediaAsset[]) => {
    remember(picked);
    change((current) => ({
      asset_ids: [...current.asset_ids, ...picked.map((asset) => asset.id).filter((id) => !current.asset_ids.includes(id))].slice(
        0,
        MAX_ASSETS,
      ),
    }));
  };

  const entries: TrayEntry[] = draft.asset_ids.map((id) => ({
    asset: assets[id] ?? PLACEHOLDER_ASSET(id),
    replacing: uploads.items.find((item) => item.replaces === id) ?? null,
  }));
  const postAssets = entries.map((entry) => entry.asset);
  // Before the format: a text post needs to know whether every chosen account is a Page (GR-30).
  const selectedIds = draft.targets.map((target) => target.social_account_id);
  const selectedAccounts = selectedIds
    .map((accountId) => allAccounts.find((account) => account.id === accountId))
    .filter((account): account is NonNullable<typeof account> => Boolean(account));
  // ---- YouTube (C-195): the route follows the platforms; a YouTube-only post uploads from the browser.
  const youtubeOnly = youtubeRoute(selectedAccounts) === "direct";
  const youtubeOptions: YouTubeOptionValues =
    draft.targets.find((target) => target.options)?.options ?? DEFAULT_YOUTUBE_OPTIONS;
  const hasVideo = (target: (typeof server.targets)[number]) => target.youtube?.route === "direct" && Boolean(target.youtube.video_id);
  const anyOnYouTube = server.targets.some(hasVideo);
  // The video is already on YouTube: edits go through the normal save, no file is needed.
  const youtubeUploaded = anyOnYouTube && server.targets.every((target) => platformOf(target.social_account_id) !== "youtube" || hasVideo(target));
  // C-247: a YouTube-only post can hold its video in the media library (an AI app put it there).
  const fromLibrary = youtubeOnly && !anyOnYouTube && postAssets.length === 1 && postAssets[0].resource_type === "video";
  const route = fromLibrary ? "media" : youtubeRoute(selectedAccounts);
  const direct = route === "direct";
  const youtubeChannel = selectedAccounts.find((account) => account.platform === "youtube");
  const ytUpload = useYouTubeUpload(youtubeUploader);
  // Try again repeats what failed: Schedule, or Publish now.
  const [directNow, setDirectNow] = useState(false);
  // The picked file's local URL (the preview) and what the browser read from it (a Short's checks).
  const [ytLocal, setYtLocal] = useState<{ file: File; url: string | null; meta: Awaited<ReturnType<typeof readVideoMeta>> } | null>(null);
  const ytFile = ytUpload.file;
  const ytFileMeta = ytLocal && ytLocal.file === ytFile ? ytLocal.meta : null;
  const ytFileUrl = ytLocal && ytLocal.file === ytFile ? ytLocal.url : null;
  const youtubeFile: AssetInfo | null = ytFile
    ? {
        id: "youtube-file",
        resource_type: "video",
        url: "",
        thumbnail_url: null,
        width: ytFileMeta?.width ?? null,
        height: ytFileMeta?.height ?? null,
        duration_s: ytFileMeta?.duration_s ?? null,
        name: ytFile.name,
      }
    : null;
  const onYouTubeFile = (file: File) => {
    // shortcut: the last picked file's URL lives until the page closes; revoke on unmount if this ever holds many.
    if (ytLocal?.url) URL.revokeObjectURL(ytLocal.url);
    setYtLocal({ file, url: typeof URL.createObjectURL === "function" ? URL.createObjectURL(file) : null, meta: null });
    void readVideoMeta(file).then((meta) => setYtLocal((current) => (current?.file === file ? { ...current, meta } : current)));
  };
  const ytPercent = ytUpload.busy && ytUpload.state.total ? Math.floor((ytUpload.state.sent / ytUpload.state.total) * 100) : null;
  const setYouTubeOptions = (patch: Partial<YouTubeOptionValues>) =>
    change((current) => ({
      targets: current.targets.map((target) =>
        platformOf(target.social_account_id) === "youtube"
          ? { ...target, options: { ...(target.options ?? DEFAULT_YOUTUBE_OPTIONS), ...patch } }
          : target,
      ),
    }));

  const isStory = draft.kind === "story";
  const isReel = draft.kind === "reel";
  const format = isStory
    ? postAssets.length === 1
      ? "story"
      : null
    : isReel
      ? postAssets.length === 1 && postAssets[0].resource_type === "video"
        ? "reel"
        : null
      : postAssets.length === 0 && pagesOnlyText(selectedAccounts, draft.caption)
      ? "text"
      : deriveFormat(postAssets);
  // The Instagram options (FR-PUB-07): shown for a post with an Instagram account that isn't a Story.
  const hasInstagram = selectedAccounts.length === 0 || selectedAccounts.some((account) => account.platform === "instagram");
  const extrasReason = extrasUnavailable({ story: isStory, kind: draft.kind, hasInstagram });
  const reelOptions = !extrasReason && format === "reel";
  // A single video for Instagram alone runs 3 seconds to 15 minutes; with a Page it keeps 90 seconds.
  const igReel = reelOptions && !selectedAccounts.some((account) => account.platform === "facebook");
  const tagCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const tag of draft.user_tags) counts[tag.asset_id] = (counts[tag.asset_id] ?? 0) + 1;
    return counts;
  }, [draft.user_tags]);
  const tagTotal = draft.asset_ids.reduce((sum, id) => sum + (tagCounts[id] ?? 0), 0);
  // Not a useMemo: React Compiler memoizes it (a manual one with these dependencies is skipped by it).
  let previewExtras: PreviewExtras | undefined;
  if (!extrasReason) {
    const tags: PreviewExtras["tags"] = {};
    for (const tag of draft.user_tags) tags[tag.asset_id] = [...(tags[tag.asset_id] ?? []), { username: tag.username, x: tag.x, y: tag.y }];
    const coverAsset = draft.cover_asset_id ? assets[draft.cover_asset_id] : undefined;
    previewExtras = {
      collaborators: draft.collaborators,
      hasLocation: Boolean(draft.location?.trim()),
      tags,
      coverUrl: coverAsset ? (coverAsset.thumbnail_url ?? coverAsset.url) : null,
      audioName: draft.audio_name?.trim() || null,
    };
  }
  const tagAsset = tagId ? assets[tagId] : undefined;
  const tagIndex = tagId ? draft.asset_ids.indexOf(tagId) : -1;
  const cropIndex = cropId ? draft.asset_ids.indexOf(cropId) : -1;
  const cropAsset = cropId ? assets[cropId] : undefined;

  // ---- accounts and captions (per account when switched on)
  const [perAccount, setPerAccount] = useState(() => initial.targets.some((target) => target.caption_override != null));

  const toggleAccount = (accountId: string) => {
    const removing = draft.targets.some((target) => target.social_account_id === accountId);
    const remaining = draft.targets.filter((target) => target.social_account_id !== accountId);
    if (removing && perAccount && remaining.length < 2) setPerAccount(false);
    change((current) => {
      if (!current.targets.some((target) => target.social_account_id === accountId)) {
        const shared = current.targets.find((target) => target.options)?.options ?? DEFAULT_YOUTUBE_OPTIONS;
        const targets = [
          ...current.targets,
          {
            social_account_id: accountId,
            caption_override: perAccount ? current.caption : null,
            options: platformOf(accountId) === "youtube" ? { ...shared, tags: [...shared.tags] } : null,
          },
        ];
        // Stories and Reels are Instagram's and Facebook's: a post for YouTube alone is a post.
        const onlyYouTube = targets.every((target) => platformOf(target.social_account_id) === "youtube");
        return onlyYouTube && current.kind !== "post" ? { targets, kind: "post" } : { targets };
      }
      const targets = current.targets.filter((target) => target.social_account_id !== accountId);
      if (!perAccount) return { targets };
      const firstCaption = targets[0]?.caption_override ?? current.caption;
      if (targets.length < 2) {
        return { caption: firstCaption, targets: targets.map((target) => ({ ...target, caption_override: null })) };
      }
      return { caption: firstCaption, targets };
    });
  };

  const onPerAccountChange = (on: boolean) => {
    setPerAccount(on);
    change((current) =>
      on
        ? { targets: current.targets.map((target) => ({ ...target, caption_override: current.caption })) }
        : {
            caption: current.targets[0]?.caption_override ?? current.caption,
            targets: current.targets.map((target) => ({ ...target, caption_override: null })),
          },
    );
  };

  const captionFor = (accountId: string | null): string => {
    const target = draft.targets.find((item) => item.social_account_id === accountId);
    return perAccount && target?.caption_override != null ? target.caption_override : draft.caption;
  };
  const captionsDiffer = perAccount && new Set(draft.targets.map((target) => target.caption_override ?? draft.caption)).size > 1;

  // ---- when
  const [whenMode, setWhenMode] = useState<WhenMode>(initialWhen === "queue" && initial.status === "draft" ? "queue" : "time");
  const [when, setWhen] = useState<ScheduleValue>(() =>
    initial.publish_at ? toZonedInputs(new Date(initial.publish_at), timeZone) : { date: "", time: "" },
  );
  const timeAt = zonedToDate(when.date, when.time, timeZone);
  const timeError =
    timeAt && timeAt.getTime() - now.getTime() < MIN_SCHEDULE_LEAD_MS ? "Pick a time at least 1 minute from now." : null;

  const onWhenChange = (value: ScheduleValue) => {
    setWhen(value);
    const at = zonedToDate(value.date, value.time, timeZone);
    change({ publish_at: at ? at.toISOString() : null });
  };

  const onModeChange = (mode: WhenMode) => {
    setWhenMode(mode);
    // Add to queue picks the time; a time left on the draft would only fail the checklist.
    change({ publish_at: mode === "queue" ? null : (timeAt?.toISOString() ?? null) });
  };

  // A YouTube-only upload goes up now with its time set on YouTube, so it can't wait for a queue slot.
  const whenNow: WhenMode = youtubeOnly ? "time" : whenMode;
  const queueWanted = editable && isDraft && whenNow === "queue";
  const slotQueries = useComposerPostingSlots(wid, selectedIds, queueWanted);
  let queue: QueuePreview;
  if (selectedIds.length === 0) queue = { state: "no-accounts" };
  else if (slotQueries.some((query) => query.isError)) queue = { state: "error" };
  else if (slotQueries.some((query) => !query.data)) queue = { state: "loading" };
  else {
    const missing = slotQueries
      .map((query, index) => (query.data?.slots.length ? null : handleOf(allAccounts.find((account) => account.id === selectedIds[index]))))
      .filter((handle): handle is string => Boolean(handle));
    const shared = sharedFreeTime(slotQueries.map((query) => query.data?.next_free_at ?? []));
    queue = missing.length ? { state: "missing", handles: missing } : shared ? { state: "ready", at: shared } : { state: "later" };
  }

  // ---- checklist (FR-PUB-10)
  const local = localChecklist({ draft, accounts: allAccounts, assets, now, youtubeFile, youtubeUploaded });
  // The API can't see a file picked for a direct upload (its youtube item wants the video uploaded): its
  // media and YouTube checks stand aside until the video is on YouTube; the local ones cover them.
  const serverChecklist =
    direct && !youtubeUploaded
      ? server.checklist.filter((item) => item.key !== "media" && item.key !== "media_files" && item.key !== "youtube")
      : server.checklist;
  const saveProblems = saveError?.code === "validation_error" ? itemsFromErrors(saveError.errors) : [];
  const checklist = mergeChecklist(local, serverChecklist, saveStatus === "saved", [...actionErrors, ...saveProblems]);
  const failingExceptTime = checklist.items.filter((item) => !item.ok && item.key !== "publish_at").length;

  const fieldTarget = (field: string | null | undefined): string => {
    if (!field || field === "targets") return "composer-accounts";
    let match = /^targets\.(\d+)\.caption_override$/.exec(field);
    if (match) {
      const target = draft.targets[Number(match[1])];
      return target && perAccount ? accountCaptionId(target.social_account_id) : CAPTION_ID;
    }
    match = /^targets\.\d+\.options(?:\.(\w+))?/.exec(field);
    if (match) return match[1] ? youtubeFieldId(match[1]) : YOUTUBE_SECTION_ID;
    if (field === "youtube_file") return YOUTUBE_DROPZONE_ID;
    match = /^targets\.(\d+)/.exec(field);
    if (match) {
      const target = draft.targets[Number(match[1])];
      return target ? accountChipId(target.social_account_id) : "composer-accounts";
    }
    match = /^asset_ids\.(\d+)/.exec(field);
    if (match) {
      const assetId = draft.asset_ids[Number(match[1])];
      return assetId ? mediaTileId(assetId) : MEDIA_ADD_ID;
    }
    if (field.startsWith("asset_ids")) return MEDIA_ADD_ID;
    if (field === "collaborators") return COLLABORATORS_ID;
    if (field === "location") return LOCATION_ID;
    if (/^user_tags/.test(field)) return MEDIA_ADD_ID;
    if (["cover_asset_id", "cover_offset_ms", "audio_name", "share_to_feed"].includes(field)) return reelOptions ? REEL_OPTIONS_ID : EXTRAS_ID;
    if (field === "caption") return perAccount && draft.targets[0] ? accountCaptionId(draft.targets[0].social_account_id) : CAPTION_ID;
    if (field === "first_comment") return FIRST_COMMENT_ID;
    if (field.startsWith("publish_at")) return WHEN_DATE_ID;
    return "composer-accounts";
  };

  const focusField = (field: string | null | undefined) => {
    if (field?.startsWith("publish_at") && whenMode !== "time") setWhenMode("time");
    requestAnimationFrame(() => {
      const element = document.getElementById(fieldTarget(field));
      if (!element) return;
      const target = element.querySelector<HTMLElement>("[data-focus-target]") ?? element;
      target.scrollIntoView?.({ block: "center", behavior: "smooth" });
      target.focus({ preventScroll: true });
    });
  };

  // ---- actions
  const schedule = useComposerSchedule(wid, postId);
  const queuePost = useComposerQueue(wid, postId);
  const publishNow = useComposerPublishNow(wid, postId);
  const unschedule = useComposerUnschedule(wid, postId);
  const put = useSaveComposerPost(wid, postId);
  const duplicate = useComposerDuplicate(wid);
  const remove = useComposerDelete(wid);
  const startYouTube = useStartYouTubeUpload(wid, postId);
  const completeYouTube = useCompleteYouTubeUpload(wid, postId);
  const [confirmPublish, setConfirmPublish] = useState(false);
  const [confirmUnschedule, setConfirmUnschedule] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const youtubeActing = startYouTube.isPending || completeYouTube.isPending || ytUpload.busy;
  const acting = schedule.isPending || queuePost.isPending || publishNow.isPending || unschedule.isPending || put.isPending || youtubeActing;

  const onActionError = (caught: unknown) => {
    // Over the plan's scheduled posts (402): the upgrade dialog names the limit, alone.
    if (isPlanLimitError(caught)) return;
    const apiError = toApiError(caught);
    if (apiError.code === "validation_error" && apiError.errors.length) {
      setActionErrors(itemsFromErrors(apiError.errors));
      toast.error(
        apiError.errors.length === 1 ? "One thing to fix in the checklist." : `${apiError.errors.length} things to fix in the checklist.`,
      );
      return;
    }
    toastError(apiError);
    // Publishing started elsewhere, or the post changed: show what is stored now.
    if (apiError.status === 409) void queryClient.invalidateQueries({ queryKey: composerKeys.post(wid, postId) });
  };

  /** Stored post after a lifecycle action: it becomes the draft, and its time fills When. */
  const afterAction = (post: ScheduledPost) => {
    reset(post);
    setUnlocked(false);
    setActionErrors([]);
    if (post.publish_at) setWhen(toZonedInputs(new Date(post.publish_at), timeZone));
    setWhenMode("time");
  };

  /** A draft's pending edits go first, so the API schedules what is on screen. */
  const saveFirst = async (): Promise<boolean> => {
    if (await settle()) return true;
    toast.error("Your latest changes aren't saved yet. Fix what's marked, then try again.");
    return false;
  };

  const onSaveDraft = async () => {
    if (await saveFirst()) toast.success("Draft saved");
  };

  /** ⋯ Unschedule, once confirmed: the post goes back to the drafts, with its edits. */
  const onUnschedule = async () => {
    setConfirmUnschedule(false);
    try {
      await unschedule.mutateAsync();
      const post = await put.mutateAsync(toRequest(draft));
      afterAction(post);
      toast.success("Moved to drafts. It won't publish until you schedule it again.");
    } catch (caught) {
      onActionError(caught);
    }
  };

  /**
   * The direct route's Schedule (C-195): save the draft (accounts, options, time), open the upload
   * on YouTube, send the file from this browser, then confirm it, which schedules the video on
   * YouTube. ``now``: Publish now, a post without a time, which YouTube publishes once processed.
   * A failure shows in the YouTube box with Try again, which runs this again.
   */
  const onScheduleOnYouTube = async (now = false) => {
    setDirectNow(now);
    const file = ytUpload.file;
    const at = now ? null : timeAt;
    if (!file || (!now && !at)) return;
    // The API opens the upload for the draft's time: a time left over from queue mode, or none for now.
    const wanted = at?.toISOString() ?? null;
    if ((draft.publish_at ? new Date(draft.publish_at).getTime() : null) !== (at?.getTime() ?? null)) change({ publish_at: wanted });
    if (!(await saveFirst())) return;
    const stored = queryClient.getQueryData<ScheduledPost>(composerKeys.post(wid, postId)) ?? server;
    let post: ScheduledPost | null = null;
    try {
      // Try again after some channels got the video sends it only to the others.
      for (const target of stored.targets.filter((item) => platformOf(item.social_account_id) === "youtube" && !hasVideo(item))) {
        // The API names a YouTube target by its channel (YouTubeUploadStart.target_id).
        const targetId = target.social_account_id;
        const session = await startYouTube.mutateAsync({
          target_id: targetId,
          file_size: file.size,
          // The API takes video/* only; a browser that can't tell (an .mkv, say) sends the common one.
          content_type: file.type.startsWith("video/") ? file.type : "video/mp4",
          file_name: file.name,
        });
        const videoId = await ytUpload.run(session.upload_url, session.chunk_bytes, file);
        post = await completeYouTube.mutateAsync({ target_id: targetId, video_id: videoId });
      }
    } catch (caught) {
      // The upload itself failed (or the page closed): the YouTube box already says why.
      if (!(caught instanceof ApiError)) return;
      if (caught.code === "validation_error" || isPlanLimitError(caught)) onActionError(caught);
      else ytUpload.failWith(errorMessage(caught)); // 429: YouTube's daily limit, with when to try again
      if (caught.status === 409) void queryClient.invalidateQueries({ queryKey: composerKeys.post(wid, postId) });
      return;
    }
    if (!post) return;
    afterAction(post);
    toast.success(post.publish_at ? youtubeCopy.scheduled(formatDayTime(post.publish_at, timeZone)) : youtubeCopy.publishing);
  };

  const onSchedule = async () => {
    if (isDraft && direct && !youtubeUploaded) {
      await onScheduleOnYouTube();
      return;
    }
    if (!isDraft) {
      put.mutate(toRequest(draft), {
        onSuccess: (post) => {
          afterAction(post);
          toast.success(post.publish_at ? `Schedule updated. It publishes ${formatDayTime(post.publish_at, timeZone)}.` : "Schedule updated.");
        },
        onError: onActionError,
      });
      return;
    }
    if (!(await saveFirst())) return;
    if (whenNow === "queue") {
      queuePost.mutate(undefined, {
        onSuccess: (post) => {
          afterAction(post);
          if (post.status === "pending_approval") toast.success(SENT_FOR_APPROVAL);
          else toast.success(post.publish_at ? `Added to the queue for ${formatDayTime(post.publish_at, timeZone)}.` : "Added to the queue.");
        },
        onError: onActionError,
      });
      return;
    }
    if (!timeAt) return;
    schedule.mutate(timeAt.toISOString(), {
      onSuccess: (post) => {
        afterAction(post);
        toast.success(post.status === "pending_approval" ? SENT_FOR_APPROVAL : `Scheduled for ${formatDayTime(post.publish_at ?? timeAt, timeZone)}.`);
      },
      onError: onActionError,
    });
  };

  const onPublishNow = async () => {
    setConfirmPublish(false);
    if (isDraft && direct && !youtubeUploaded) {
      await onScheduleOnYouTube(true);
      return;
    }
    try {
      if (isDraft) {
        if (!(await saveFirst())) return;
      } else if (dirty) {
        reset(await put.mutateAsync(toRequest(draft)));
      }
      const post = await publishNow.mutateAsync();
      reset(post);
      toast.success(post.status === "pending_approval" ? SENT_FOR_APPROVAL : "Publishing started.");
    } catch (caught) {
      onActionError(caught);
    }
  };

  const onEditAndRetry = () =>
    put.mutate(toRequest(draft), {
      onSuccess: () => toast.success("Back to draft. Fix what's needed, then schedule it again."),
      onError: onActionError,
    });

  const onDuplicate = async () => {
    if (isDraft) await settle();
    // The copy opens in its own composer. A scheduled post's edits aren't saved until Update
    // schedule, so leaving for the copy asks first, as a link out of the page does (useLeaveWarning).
    else if (dirty && !window.confirm(LEAVE_WARNING)) return;
    duplicate.mutate(postId, {
      onSuccess: (copy) => {
        toast.success("Duplicated. You're editing the copy.");
        router.push(composerHref(slug, copy.id));
      },
      onError: (caught) => toastError(caught),
    });
  };

  const onDelete = () =>
    remove.mutate(postId, {
      onSuccess: () => {
        discard();
        toast.success("Post deleted");
        router.push(scheduleHref(slug));
      },
      onError: (caught) => toastError(caught),
    });

  // ---- what the buttons can do now, and why not (UX-SCR-13: disabled buttons say why)
  const fixText = checklist.failing === 1 ? "Fix the item in the checklist" : `Fix the ${checklist.failing} items in the checklist`;
  let scheduleBlock: string | null = null;
  if (!checklist.ready) scheduleBlock = `${fixText} to ${isDraft ? "schedule" : "update the schedule"}.`;
  else if (uploads.busy) scheduleBlock = "Wait for the uploads to finish.";
  else if (ytUpload.busy) scheduleBlock = "Wait for the upload to YouTube to finish.";
  else if (isDraft && whenNow === "queue" && queue.state === "missing") scheduleBlock = "Set posting times for every account, or pick a time.";
  else if ((!isDraft || whenNow === "time") && !timeAt) {
    scheduleBlock = youtubeOnly || !isDraft ? "Pick a date and time." : "Pick a date and time, or add the post to the queue.";
  }
  else if (!isDraft && !dirty) scheduleBlock = "Change something to update the schedule.";
  let publishBlock: string | null = null;
  if (failingExceptTime > 0) publishBlock = `Fix the checklist to publish now.`;
  else if (uploads.busy) publishBlock = "Wait for the uploads to finish.";
  else if (ytUpload.busy) publishBlock = "Wait for the upload to YouTube to finish.";
  // A video already on YouTube goes live at its time; Update schedule changes the time.
  else if (youtubeOnly && youtubeUploaded) publishBlock = youtubeCopy.noPublishNow;
  // When both buttons are blocked for the same reason, it is said once, for both of them.
  const publishReason = publishBlock !== scheduleBlock ? publishBlock : null;
  const scheduleLabel = !isDraft ? "Update schedule" : needsApproval ? "Send for approval" : whenNow === "queue" ? "Add to queue" : "Schedule";

  const publishAtLabel = server.status === "scheduled" && server.publish_at ? server.publish_at : null;

  return (
    <ComposerTools wid={wid} timeZone={timeZone} now={now} accounts={igAccounts}>
    <div className="w-full p-4 pt-0 md:p-6 md:pt-0">
      {/* The title row keeps More beside the title on phones (UI-ISS-115): the status and save
          state wrap inside their own group instead of pushing More onto a line of its own. */}
      <header className={cn(STICKY_PAGE_HEADER, "flex items-center gap-3 pt-4")}>
        <div className="min-w-max flex-1">
          <BackLink href={scheduleHref(slug)} label="Schedule" />
          <h1 className={PAGE_TITLE}>Post</h1>
        </div>
        <div className="flex min-w-0 flex-wrap items-center justify-end gap-x-3 gap-y-1">
          <Badge data-testid="status-pill" tone={STATUS_TONE[server.status]} size="md">
            {STATUS_LABEL[server.status]}
          </Badge>
          {editable ? <SaveState status={saveStatus} autosave={isDraft} onRetry={() => void flush()} /> : null}
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon-lg" aria-label="More actions">
              <EllipsisVertical aria-hidden />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={() => void onDuplicate()} disabled={duplicate.isPending}>
              <Copy aria-hidden /> Duplicate
            </DropdownMenuItem>
            {server.status === "scheduled" || server.status === "pending_approval" ? (
              <DropdownMenuItem onSelect={() => setConfirmUnschedule(true)} disabled={acting}>
                <Undo2 aria-hidden /> {server.status === "pending_approval" ? "Move to drafts" : "Unschedule"}
              </DropdownMenuItem>
            ) : null}
            <DropdownMenuSeparator />
            <DropdownMenuItem variant="destructive" onSelect={() => setConfirmDelete(true)} disabled={server.status === "publishing"}>
              <Trash2 aria-hidden /> Delete
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </header>
      {saveStatus === "error" && saveError && saveError.code !== "validation_error" ? (
        <Alert tone="danger" icon={<AlertCircle />} className="mt-3">
          {errorMessage(saveError)}
        </Alert>
      ) : null}

      <StatusBanner
        post={server}
        accounts={allAccounts}
        timeZone={timeZone}
        now={now}
        onEditAndRetry={onEditAndRetry}
        retrying={put.isPending}
        wid={wid}
        youtubeProgress={ytPercent}
      />
      <ApprovalPanel post={server} wid={wid} canApprove={canApprove} timeZone={timeZone} now={now} />

      <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
        <div className="min-w-0 space-y-4 lg:max-w-[640px]">
          <fieldset disabled={!editable} className="min-w-0 space-y-4">
            <legend className="sr-only">{editable ? "Post" : locked ? "Post (press Edit to change it)" : "Post (read-only)"}</legend>
            <AccountPicker
              accounts={igAccounts}
              loading={accountsQuery.isPending}
              selected={selectedIds}
              onToggle={toggleAccount}
              slug={slug}
            />
            <PostTypeSection
              value={draft.kind}
              onChange={(kind) => change({ kind })}
              reelAvailable={selectedAccounts.some((account) => account.platform === "facebook")}
              instagramToo={selectedAccounts.some((account) => account.platform === "instagram")}
              youtubeOnly={youtubeOnly}
            />
            {direct ? (
              <Section id="composer-youtube-video" title="Video">
                <YouTubeDropzone
                  upload={ytUpload}
                  channelName={youtubeChannel ? handleOf(youtubeChannel) : "your channel"}
                  readOnly={!editable}
                  uploaded={youtubeUploaded}
                  onPicked={onYouTubeFile}
                  onRetry={() => void onScheduleOnYouTube(directNow)}
                />
              </Section>
            ) : null}
            {route === "media" && anyOnYouTube ? (
              <Alert tone="warning" icon={<AlertCircle />} data-testid="youtube-add-to-tray">
                {youtubeCopy.addToTray}
              </Alert>
            ) : null}
            {youtubeOnly && draft.asset_ids.length === 0 ? null : (
            <MediaTray
              entries={entries}
              uploads={newUploads}
              format={format}
              notice={fileNotice}
              readOnly={!editable}
              onFiles={addFiles}
              onOpenLibrary={() => setLibraryOpen(true)}
              onRemove={(assetId) => change((current) => ({ asset_ids: current.asset_ids.filter((id) => id !== assetId) }))}
              onMove={(from, to) => change((current) => ({ asset_ids: moveItem(current.asset_ids, from, to) }))}
              onCrop={setCropId}
              onTag={extrasReason ? undefined : setTagId}
              tagCounts={tagCounts}
              igReel={igReel}
              videoMaxMb={server.video_max_mb ?? DEFAULT_VIDEO_MAX_MB}
              onRetryUpload={uploads.retry}
              onRemoveUpload={uploads.remove}
            />
            )}
            {youtubeOnly ? null : (
            <InstagramExtras
              draft={draft}
              onChange={(patch) => change(patch)}
              unavailable={extrasReason}
              isReel={reelOptions}
              video={assets[draft.asset_ids[0]]}
              cover={draft.cover_asset_id ? assets[draft.cover_asset_id] : undefined}
              coverBusy={coverUploads.busy}
              coverNotice={coverNotice ?? coverUploads.items.find((item) => item.status === "failed")?.error ?? null}
              onPickCover={pickCover}
              tagTotal={tagTotal}
            />
            )}
            {route ? <YouTubeOptions options={youtubeOptions} onChange={setYouTubeOptions} route={fromLibrary ? "library" : route} wid={wid} upload={upload} saved={savedThumbnail(server.targets, youtubeOptions.thumbnail_media_id)} /> : null}
            {isStory ? null : (
            <>
            <CaptionEditor
              wid={wid}
              slug={slug}
              groups={groups}
              groupsLoading={groupsQuery.isPending}
              caption={draft.caption}
              onCaptionChange={(caption) => change({ caption })}
              perAccount={perAccount}
              canPerAccount={draft.targets.length > 1}
              onPerAccountChange={onPerAccountChange}
              label={youtubeOnly ? "Description" : "Caption"}
              accountCaptions={draft.targets.map((target) => ({
                accountId: target.social_account_id,
                label: handleOf(allAccounts.find((account) => account.id === target.social_account_id)),
                noun: platformOf(target.social_account_id) === "youtube" ? "Description" : "Caption",
                value: target.caption_override ?? draft.caption,
                maxChars: captionLimit([allAccounts.find((account) => account.id === target.social_account_id)?.platform ?? "instagram"]),
              }))}
              maxChars={captionLimit(
                draft.targets
                  .filter((target) => target.caption_override == null)
                  .map((target) => allAccounts.find((account) => account.id === target.social_account_id)?.platform ?? "instagram"),
              )}
              onAccountCaptionChange={(index, value) =>
                change((current) => ({
                  targets: current.targets.map((target, position) => (position === index ? { ...target, caption_override: value } : target)),
                  ...(index === 0 ? { caption: value } : {}),
                }))
              }
            />
            {youtubeOnly ? null : (
            <FirstCommentEditor
              wid={wid}
              slug={slug}
              groups={groups}
              groupsLoading={groupsQuery.isPending}
              value={draft.first_comment ?? ""}
              onChange={(value) => change({ first_comment: value })}
            />
            )}
            </>
            )}
            <AutomationSection
              wid={wid}
              slug={slug}
              postId={postId}
              linked={server.automations}
              accounts={selectedAccounts.filter((account) => account.platform === "instagram")}
              plan={workspace.plan}
              readOnly={!editable}
              beforeCreate={isDraft ? settle : async () => !dirty}
            />
            {editable || locked ? (
              <WhenSection
                mode={isDraft ? whenNow : "time"}
                onModeChange={onModeChange}
                value={when}
                onChange={onWhenChange}
                timeZone={timeZone}
                error={locked ? null : timeError}
                queue={queue}
                scheduledAt={publishAtLabel}
                allowQueue={isDraft && !youtubeOnly}
                slug={slug}
                now={now}
                bestFor={
                  selectedAccounts[0] ? { wid, accountId: selectedAccounts[0].id, handle: handleOf(selectedAccounts[0]) } : null
                }
              />
            ) : null}
          </fieldset>

          {locked ? (
            <div
              ref={reserveBottomBar}
              role="region"
              aria-label="Post actions"
              className={cn(
                "sticky bottom-0 z-10 -mx-4 border-t border-line bg-canvas px-4 py-3 md:mx-0 md:rounded-xl md:border md:bg-panel",
                BOTTOM_BAR,
              )}
            >
              <div className="flex flex-wrap items-center gap-2">
                <p className="text-sm text-fg-secondary">Scheduled. Press Edit to change it.</p>
                <Button size="lg" className="ml-auto" onClick={() => setUnlocked(true)}>
                  <Pencil aria-hidden />
                  Edit
                </Button>
              </div>
            </div>
          ) : null}
          {editable ? (
            <>
              <PostChecklist
                items={checklist.items}
                failing={checklist.failing}
                hrefFor={(field) => `#${fieldTarget(field)}`}
                onFix={focusField}
              />
              {/* Sticky, but never over the focused control, and in the flow on short viewports (UI-ISS-014). */}
              <div
                ref={reserveBottomBar}
                role="region"
                aria-label="Post actions"
                className={cn(
                  "sticky bottom-0 z-10 -mx-4 border-t border-line bg-canvas px-4 py-3 md:mx-0 md:rounded-xl md:border md:bg-panel",
                  BOTTOM_BAR,
                )}
              >
                <div className="flex flex-wrap items-center gap-2">
                  {/* A scheduled post saves with Update schedule; unscheduling is in ⋯ and asks first. */}
                  {isDraft ? (
                    <Button variant="ghost" size="lg" onClick={() => void onSaveDraft()} disabled={acting}>
                      Save draft
                    </Button>
                  ) : (
                    <Button variant="ghost" size="lg" onClick={() => afterAction(server)} disabled={acting}>
                      Cancel
                    </Button>
                  )}
                  <DisabledReason reason={publishBlock}>
                    <Button
                      variant="secondary"
                      size="lg"
                      disabled={Boolean(publishBlock) || acting}
                      loading={publishNow.isPending}
                      onClick={() => setConfirmPublish(true)}
                    >
                      <Send aria-hidden />
                      Publish now
                    </Button>
                  </DisabledReason>
                  <DisabledReason reason={scheduleBlock} className="ml-auto">
                    <Button
                      size="lg"
                      disabled={Boolean(scheduleBlock) || acting}
                      loading={schedule.isPending || queuePost.isPending || (put.isPending && !isDraft) || youtubeActing}
                      onClick={() => void onSchedule()}
                    >
                      {scheduleLabel}
                    </Button>
                  </DisabledReason>
                </div>
                {scheduleBlock || publishReason ? (
                  // On a short viewport the reasons share one line; the buttons keep the full text
                  // through aria-describedby, and the checklist above lists every item to fix.
                  <div className="mt-2 space-y-1 text-xs text-fg-secondary short:truncate">
                    {scheduleBlock ? (
                      <p id="composer-schedule-reason" className="short:inline" data-testid="schedule-reason">
                        {scheduleLabel}
                        {publishBlock === scheduleBlock ? " and Publish now" : ""}: {scheduleBlock}
                      </p>
                    ) : null}{" "}
                    {publishReason ? (
                      <p id="composer-publish-reason" className="short:inline">
                        Publish now: {publishReason}
                      </p>
                    ) : null}
                  </div>
                ) : null}
              </div>
            </>
          ) : null}
        </div>

        <aside aria-label="Preview" className="min-w-0 lg:sticky lg:top-6 lg:self-start">
          <PostPreview
            wid={wid}
            accounts={selectedAccounts}
            identities={identities}
            captionFor={captionFor}
            captionsDiffer={captionsDiffer}
            assets={postAssets.filter((asset) => asset.url)}
            format={format}
            firstComment={draft.first_comment}
            extras={previewExtras}
            youtube={
              route
                ? {
                    title: youtubeOptions.title,
                    format: youtubeOptions.format,
                    videoUrl: direct ? ytFileUrl : postAssets[0]?.resource_type === "video" ? postAssets[0].url || null : null,
                    thumbnailUrl: savedThumbnail(server.targets, youtubeOptions.thumbnail_media_id)?.thumbnail_url ?? null,
                  }
                : undefined
            }
          />
        </aside>
      </div>

      {libraryOpen ? (
        <MediaLibraryDialog
          open={libraryOpen}
          onOpenChange={setLibraryOpen}
          wid={wid}
          inPost={draft.asset_ids}
          slots={Math.max(0, MAX_ASSETS - draft.asset_ids.length - newUploads.length)}
          onAdd={addFromLibrary}
        />
      ) : null}
      {tagId && tagAsset ? (
        <TagDialog
          key={tagId}
          open
          onOpenChange={(open) => !open && setTagId(null)}
          asset={tagAsset}
          label={assetLabel(tagAsset, Math.max(0, tagIndex))}
          tags={draft.user_tags.filter((tag) => tag.asset_id === tagId).map((tag) => ({ username: tag.username, x: tag.x, y: tag.y }))}
          onSave={(tags) =>
            change((current) => ({
              user_tags: [
                ...current.user_tags.filter((tag) => tag.asset_id !== tagId),
                ...tags.map((tag) => ({ asset_id: tagId, username: tag.username, x: tag.x, y: tag.y })),
              ],
            }))
          }
        />
      ) : null}
      {cropId && cropAsset ? (
        <CropDialog
          key={cropId}
          open
          onOpenChange={(open) => !open && setCropId(null)}
          asset={cropAsset}
          label={assetLabel(cropAsset, Math.max(0, cropIndex))}
          source={{ file: localFiles[cropId] ?? null, url: cropAsset.url, name: cropAsset.name ?? "photo.jpg" }}
          cropper={cropper}
          onCropped={(file) => uploads.add(file, cropId)}
        />
      ) : null}

      <AlertDialog open={confirmPublish} onOpenChange={setConfirmPublish}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Publish now?</AlertDialogTitle>
            <AlertDialogDescription>
              It goes live on {selectedAccounts.map((account) => handleOf(account)).join(", ") || "the selected accounts"} straight away.
              You can&apos;t change it once publishing starts.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={() => void onPublishNow()}>Publish now</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={confirmUnschedule} onOpenChange={setConfirmUnschedule}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Unschedule this post?</AlertDialogTitle>
            <AlertDialogDescription>
              It won&apos;t publish until you schedule it again.{anyOnYouTube ? ` ${youtubeCopy.removedFromChannel}` : ""}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={() => void onUnschedule()}>Unschedule</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={confirmDelete} onOpenChange={setConfirmDelete}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this post?</AlertDialogTitle>
            <AlertDialogDescription>
              {server.status === "published" || server.status === "partially_published"
                ? youtubeOnly
                  ? youtubeCopy.stillOnYouTube
                  : "It stays on Instagram and in Posts; only the Schedule copy is removed."
                : `It won't be published, and it can't be restored.${anyOnYouTube ? ` ${youtubeCopy.removedFromChannel}` : ""}`}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={onDelete}>
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
    </ComposerTools>
  );
}

/** Drafts: "Saved" once the API has the latest edit. Scheduled posts: edits wait for Update schedule. */
function SaveState({ status, autosave, onRetry }: { status: PostSaveStatus; autosave: boolean; onRetry: () => void }) {
  return (
    <div className="flex items-center gap-2 text-xs text-fg-secondary">
      <p role="status" aria-live="polite" data-testid="save-status" className="flex items-center gap-1">
        {status === "saved" ? (
          <>
            <Check className="size-3.5" aria-hidden /> Saved
          </>
        ) : status === "saving" ? (
          <>
            <Spinner size="sm" /> Saving…
          </>
        ) : status === "unsaved" ? (
          "Unsaved changes"
        ) : (
          <span className="flex items-center gap-1 text-danger-fg">
            <AlertCircle className="size-3.5" aria-hidden /> Not saved
          </span>
        )}
      </p>
      {status === "error" && autosave ? (
        <Button variant="ghost" size="sm" onClick={onRetry}>
          <RotateCw aria-hidden /> Retry
        </Button>
      ) : null}
    </div>
  );
}
