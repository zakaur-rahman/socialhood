"use client";

import { useState, type FormEvent } from "react";
import { toast } from "sonner";

import { ErrorState } from "@/components/states/ErrorState";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { toApiError } from "@/lib/api/errors";
import { useEditPost, usePostText } from "@/lib/api/queries/posts";
import type { PostText, SocialAccount } from "@/lib/api/types";
import { errorMessage } from "@/lib/copy";
import { PLATFORM_LABEL } from "@/lib/inbox/format";
import { useCurrentWorkspace } from "@/lib/workspace";

type Props = { postId: string; platform: SocialAccount["platform"]; onClose: () => void };

/** C-243: change a published post's text on its platform: a YouTube video's title and description, or a Facebook post's text. */
export function EditPostDialog({
  open,
  onOpenChange,
  ...props
}: Omit<Props, "onClose"> & { open: boolean; onOpenChange: (open: boolean) => void }) {
  const label = PLATFORM_LABEL[props.platform];
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>{props.platform === "youtube" ? "Edit video" : "Edit post"}</DialogTitle>
          <DialogDescription>
            It changes on {label} as soon as you save. {props.platform === "youtube" ? "The video itself" : "The media"} can&apos;t be
            replaced.
          </DialogDescription>
        </DialogHeader>
        <Loader {...props} onClose={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function Loader(props: Props) {
  const text = usePostText(useCurrentWorkspace().id, props.postId);
  if (text.isError) return <ErrorState error={text.error} onRetry={() => void text.refetch()} />;
  if (text.isPending) {
    return (
      <div role="status" aria-label="Loading the post" className="space-y-4">
        <Skeleton className="h-9 w-full" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }
  return <EditForm {...props} saved={text.data} />;
}

function EditForm({ postId, platform, onClose, saved }: Props & { saved: PostText }) {
  const youtube = platform === "youtube";
  const edit = useEditPost(useCurrentWorkspace().id, postId);
  const [title, setTitle] = useState(saved.title ?? "");
  const [text, setText] = useState(saved.text);
  const failed = edit.error ? toApiError(edit.error) : null;
  const problem = (field: string) => failed?.errors.find((item) => item.field === field)?.message;
  const unchanged = title === (saved.title ?? "") && text === saved.text;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    edit.mutate(
      { title: youtube ? title : null, text },
      {
        onSuccess: () => {
          toast.success(`Changed on ${PLATFORM_LABEL[platform]}`);
          onClose();
        },
      },
    );
  };

  return (
    <form onSubmit={submit} className="grid gap-4">
      {youtube ? (
        <Field>
          <FieldLabel>Title</FieldLabel>
          <Input required maxLength={100} value={title} onChange={(event) => setTitle(event.target.value)} />
          <FieldError>{problem("title")}</FieldError>
        </Field>
      ) : null}
      <Field>
        <FieldLabel>{youtube ? "Description" : "Text"}</FieldLabel>
        <Textarea required={!youtube} rows={8} className="max-h-[45dvh]" value={text} onChange={(event) => setText(event.target.value)} />
        <FieldError>{problem("text")}</FieldError>
      </Field>
      {failed && !failed.errors.length ? (
        <p role="alert" className="text-sm text-danger-fg">
          {errorMessage(edit.error)}
        </p>
      ) : null}
      <DialogFooter>
        <Button type="button" variant="ghost" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" loading={edit.isPending} disabled={unchanged}>
          Save
        </Button>
      </DialogFooter>
    </form>
  );
}
