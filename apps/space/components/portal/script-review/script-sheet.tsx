/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useEffect, useRef, useState } from "react";
import type { ReactNode, RefObject } from "react";
import { ChevronDown, CircleHelp, MessageSquare, Trash2 } from "lucide-react";
import { v4 as uuidv4 } from "uuid";
// plane imports
import { useTranslation } from "@plane/i18n";
import { Button } from "@makeplane/propel/components/button";
import { VideoReferences } from "@plane/blocks/video-references";
import type { TVideoReaction } from "@plane/blocks/video-references";
import type {
  TZilPortalScript,
  TZilPortalScriptComment,
  TZilPortalScriptPart,
  TZilPortalScriptVerdict,
} from "@plane/types";
import { cn } from "@plane/utils";

const TEXTAREA =
  "w-full resize-none rounded-md border border-subtle bg-surface-1 p-3 text-13 text-primary placeholder:text-placeholder focus:border-accent-strong focus:outline-none";

/** The part id of the post's copy, which is read and commented on like one more. */
const COPY = "copy";
const copyOf = (script: Pick<TZilPortalScript, "sections">) =>
  script.sections.find((section) => section.kind === "copy")?.text;

/** What the client reads and comments on, part by part, as plain text. */
export const readable = (script: Pick<TZilPortalScript, "parts" | "sections">) => {
  const copy = copyOf(script);
  return [
    ...script.parts.map(({ id, voice, screen, visual }) => ({
      id,
      text: [voice, screen, visual].filter(Boolean).join("\n"),
    })),
    ...(copy ? [{ id: COPY, text: copy }] : []),
  ];
};

/** Where `words` read in `text`, each time. */
function placesOf(text: string, words: string) {
  const places: number[] = [];
  for (let at = words ? text.indexOf(words) : -1; at >= 0; at = text.indexOf(words, at + 1)) places.push(at);
  return places;
}

/** The text of a part with the passages the client commented marked. `before`: what the part says over it. */
function Marked({
  text,
  before = "",
  comments,
}: {
  text: string;
  before?: string;
  comments: TZilPortalScriptComment[];
}) {
  // in reading order (inserted by position: apps/space can't use toSorted)
  const found: { quote: string; at: number }[] = [];
  for (const { quote, nth = 0 } of comments) {
    const at = placesOf(text, quote)[nth - placesOf(before, quote).length];
    if (at === undefined) continue;
    const index = found.findIndex((item) => item.at > at);
    found.splice(index < 0 ? found.length : index, 0, { quote, at });
  }
  const pieces: ReactNode[] = [];
  let from = 0;
  for (const { quote, at } of found) {
    if (at < from) continue;
    pieces.push(text.slice(from, at));
    pieces.push(
      <mark key={at} className="rounded-xs border-b-2 border-warning-strong bg-warning-subtle text-primary">
        {quote}
      </mark>
    );
    from = at + quote.length;
  }
  pieces.push(text.slice(from));
  return <>{pieces}</>;
}

/** One timed part: its name and time, what is said (big), the on-screen text and what is shown. */
type TUnadded = RefObject<Map<string, Omit<TZilPortalScriptComment, "id">>>;
type TPartChange = { new?: boolean; voice?: string; screen?: string; visual?: string };

function ScriptPart({
  part,
  comments,
  editable,
  change,
  onComment,
  onRemoveComment,
  unadded,
}: {
  part: TZilPortalScriptPart;
  comments: TZilPortalScriptComment[];
  editable: boolean;
  /** what changed in this part since the copy before (v2 and later) */
  change?: TPartChange;
  onComment: (comment: Omit<TZilPortalScriptComment, "id">) => void;
  onRemoveComment: (id: string) => void;
  unadded?: TUnadded;
}) {
  const { t } = useTranslation();
  const body = useRef<HTMLDivElement>(null);
  const [quote, setQuote] = useState<string | null>(null);
  const [nth, setNth] = useState(0);
  const [text, setText] = useState("");
  const [showBefore, setShowBefore] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  // the comment box (right under the selection) takes the focus without scrolling the panel
  useEffect(() => {
    if (!quote || !box.current) return;
    box.current.focus({ preventScroll: true });
  }, [quote]);

  // a phrase selected inside this part opens the comment box under it
  const pick = () => {
    if (!editable) return;
    const selection = window.getSelection();
    const picked = selection?.toString().trim() ?? "";
    if (!picked || !selection?.anchorNode || !body.current?.contains(selection.anchorNode)) return;
    // which of the times it reads, without the labels
    const range = selection.getRangeAt(0);
    const over = document.createRange();
    over.setStart(body.current, 0);
    over.setEnd(range.startContainer, range.startOffset);
    const before = over.cloneContents();
    for (const label of Array.from(before.querySelectorAll("[data-label]"))) label.remove();
    const said = before.textContent ?? "";
    setNth(placesOf(said + picked, picked).filter((at) => at < said.trimEnd().length).length);
    setQuote(picked.slice(0, 500));
    readsNow.current = reads;
  };
  // the team can send another version with the box open: words that aren't there any more aren't quoted
  const reads = [part.voice, part.screen, part.visual].filter(Boolean).join("\n");
  const readsNow = useRef(reads);
  const about = quote && (reads === readsNow.current || reads.includes(quote)) ? { quote, nth } : { quote: "", nth: 0 };
  // deciding takes the one still being written along
  useEffect(() => {
    const open = unadded?.current;
    if (!open) return;
    if (quote && text.trim()) open.set(part.id, { part_id: part.id, ...about, text: text.trim() });
    else open.delete(part.id);
  });
  const add = () => {
    if (!quote || !text.trim()) return;
    onComment({ part_id: part.id, ...about, text: text.trim() });
    setQuote(null);
    setText("");
    window.getSelection()?.removeAllRanges();
  };

  return (
    <div className={cn(change && "-mx-3 rounded-md bg-accent-subtle/40 px-3 py-2")}>
      <p className="flex flex-wrap items-center gap-x-2 text-12 text-tertiary">
        <span className="font-medium text-secondary">{part.label}</span>
        {part.time && <span>{part.time}</span>}
        {change && (
          <span className="text-accent-primary">
            · {change.new ? t("zil_portal.scripts.new_part") : t("zil_portal.scripts.changed")}
          </span>
        )}
        {change && !change.new && (
          <button
            type="button"
            onClick={() => setShowBefore((open) => !open)}
            className="ml-auto text-accent-primary hover:underline"
          >
            {showBefore ? t("zil_portal.scripts.hide_before") : t("zil_portal.scripts.see_before")}
          </button>
        )}
      </p>
      {change && !change.new && showBefore && (
        <div className="mt-1 space-y-1 rounded-md bg-surface-1 px-3 py-2 text-13 text-tertiary">
          <p className="text-11 font-medium">{t("zil_portal.scripts.before")}</p>
          {(["voice", "screen", "visual"] as const).map((field) =>
            change[field] !== undefined ? (
              <p key={field} className="whitespace-pre-wrap">
                {change[field] || "—"}
              </p>
            ) : null
          )}
        </div>
      )}
      <div
        ref={body}
        role="group"
        aria-label={part.label}
        onMouseUp={pick}
        onTouchEnd={pick}
        className="mt-1 space-y-1.5"
      >
        {part.voice && (
          <p className="text-14 leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap text-primary">
            <Marked text={part.voice} comments={comments} />
          </p>
        )}
        {part.screen && (
          <p className="text-13 leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap text-secondary">
            <span data-label className="text-tertiary">
              {t("zil_portal.scripts.part_on_screen")}:{" "}
            </span>
            <Marked text={part.screen} before={part.voice ?? ""} comments={comments} />
          </p>
        )}
        {part.visual && (
          <p className="text-13 leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap text-secondary">
            <span data-label className="text-tertiary">
              {t("zil_portal.scripts.part_visual")}:{" "}
            </span>
            <Marked
              text={part.visual}
              before={[part.voice, part.screen].filter(Boolean).join("\n")}
              comments={comments}
            />
          </p>
        )}
      </div>
      {comments.length > 0 && (
        <ul className="mt-3 space-y-2">
          {comments.map((comment) => (
            <li
              key={comment.id}
              className="flex items-start gap-2 rounded-md border border-dashed border-subtle bg-layer-1 px-3 py-2"
            >
              <MessageSquare className="mt-0.5 size-3.5 flex-shrink-0 text-tertiary" aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <p className="text-11 text-tertiary">{t("zil_portal.scripts.your_comment")}</p>
                <p className="text-13 whitespace-pre-wrap text-primary">{comment.text}</p>
              </div>
              {editable && (
                <button
                  type="button"
                  onClick={() => onRemoveComment(comment.id)}
                  aria-label={t("delete")}
                  className="rounded-sm p-1 text-tertiary hover:bg-layer-1 hover:text-danger-primary"
                >
                  <Trash2 className="size-3.5" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {quote && (
        <div className="mt-3 space-y-2 rounded-md border border-subtle bg-surface-1 p-3">
          <p className="text-13">
            <mark className="rounded-xs bg-warning-subtle box-decoration-clone px-1 py-0.5 text-primary">{quote}</mark>
          </p>
          <textarea
            ref={box}
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder={t("zil_portal.scripts.comment_placeholder")}
            rows={2}
            maxLength={5000}
            className={TEXTAREA}
          />
          <div className="flex justify-end gap-2">
            <Button variant="secondary" size="lg" stretch="auto" label={t("cancel")} onClick={() => setQuote(null)} />
            <Button
              variant="primary"
              size="lg"
              stretch="auto"
              label={t("zil_portal.scripts.comment_add")}
              disabled={!text.trim()}
              onClick={add}
            />
          </div>
        </div>
      )}
    </div>
  );
}

type Props = {
  script: TZilPortalScript;
  verdict: TZilPortalScriptVerdict;
  /** false once the review was sent (or a team member is previewing) */
  editable: boolean;
  /** false when the script's window for changes closed: the client can't comment on passages */
  commentable?: boolean;
  /** `now`: it is one touch, not typing that goes on */
  onChange: (verdict: TZilPortalScriptVerdict, now?: boolean) => void;
  /** the comments being written, not added yet, by part */
  unadded?: TUnadded;
};

/**
 * A script as the client reads it, top to bottom: its number and title, the details box as chips
 * and the goal; the script part by part and the post's copy; what the team needs confirmed; the references,
 * open; and folded, last, how it will be shot.
 */
export function PortalScriptSheet({ script, verdict, editable, commentable = true, onChange, unadded }: Props) {
  const { t } = useTranslation();
  const comment = (value: Omit<TZilPortalScriptComment, "id">) =>
    onChange({ ...verdict, comments: [...verdict.comments, { ...value, id: uuidv4() }] });
  const removeComment = (id: string) =>
    onChange({ ...verdict, comments: verdict.comments.filter((item) => item.id !== id) });
  // the references stay open (the client has to see them); how it will be shot folds
  const references = script.sections.find((section) => section.kind === "references");
  const sections = (["copy", "production"] as const)
    .map((kind) => script.sections.find((section) => section.kind === kind))
    .filter((section) => !!section)
    .filter((section) => !section.text);
  // the post's copy, one more thing to read and comment on
  const copy = copyOf(script);
  const parts = copy
    ? [
        ...script.parts,
        {
          id: COPY,
          label: t("zil_portal.scripts.section.copy"),
          time: null,
          voice: copy,
          screen: null,
          visual: null,
        },
      ]
    : script.parts;
  const react = editable
    ? (link: string, reaction: TVideoReaction | null) => {
        const reactions = { ...verdict.reactions };
        if (reaction) reactions[link] = reaction;
        else delete reactions[link];
        onChange({ ...verdict, reactions }, true);
      }
    : undefined;

  return (
    <article className="space-y-6">
      {/* number, title, details and goal */}
      <header className="space-y-3">
        <div className="space-y-1">
          <p className="text-12 text-tertiary">
            {script.code}
            {(script.version ?? 1) > 1 && ` · ${t("zil_portal.scripts.version", { version: script.version })}`}
          </p>
          <h4 className="text-20 font-medium break-words text-primary">{script.title}</h4>
        </div>
        {script.details.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {script.details.map((detail) => (
              <span
                key={detail}
                className="inline-flex items-center rounded-sm border border-subtle px-1.5 py-0.5 text-11 text-secondary"
              >
                {detail}
              </span>
            ))}
          </div>
        )}
        {script.objective && (
          <p className="text-13 text-secondary">
            <span className="text-tertiary">{t("zil_portal.scripts.objective")}: </span>
            {script.objective}
          </p>
        )}
      </header>

      {/* on a new version: what the client asked for on the one before */}
      {script.previous_feedback &&
        (script.previous_feedback.comments?.length ||
          script.previous_feedback.answers?.length ||
          script.previous_feedback.reason) && (
          <section className="space-y-2 rounded-md border border-subtle bg-layer-1 p-4">
            <h5 className="text-13 font-medium text-primary">
              {t("zil_portal.scripts.asked_title", { version: script.previous_feedback.version })}
            </h5>
            {script.previous_feedback.comments?.map((item) => (
              <p key={`${item.part_id}-${item.quote}-${item.text}`} className="text-13 text-secondary">
                {item.quote && <span className="font-medium text-primary">«{item.quote}» </span>}
                {item.text}
              </p>
            ))}
            {script.previous_feedback.answers?.map((item) => (
              <p key={item.question} className="text-13 text-secondary">
                <span className="font-medium text-primary">{item.question}</span> {item.answer}
              </p>
            ))}
            {script.previous_feedback.reason && (
              <p className="text-13 text-secondary">{script.previous_feedback.reason}</p>
            )}
          </section>
        )}

      {/* the script */}
      <div className="space-y-5">
        {parts.map((part) => (
          <ScriptPart
            key={part.id}
            part={part}
            comments={verdict.comments.filter((item) => item.part_id === part.id)}
            editable={editable && commentable}
            change={script.changes?.[part.id]}
            onComment={comment}
            onRemoveComment={removeComment}
            unadded={unadded}
          />
        ))}
        {script.body_html && (
          <div
            className="text-16 leading-relaxed text-primary"
            // the team's own text, sanitized by the API like every portal page
            dangerouslySetInnerHTML={{ __html: script.body_html }}
          />
        )}
        {editable && commentable && parts.length > 0 && (
          <p className="text-12 text-tertiary">{t("zil_portal.scripts.select_hint")}</p>
        )}
      </div>

      {/* what the team needs the client to confirm */}
      {script.questions.length > 0 && (
        <section className="space-y-3 rounded-md border border-warning-strong bg-warning-subtle p-4">
          <h5 className="flex items-center gap-1.5 text-13 font-medium text-warning-primary">
            <CircleHelp className="size-4" aria-hidden="true" />
            {t("zil_portal.scripts.confirm_title")}
          </h5>
          {script.questions.map((question) => (
            <label key={question.id} className="block space-y-1.5">
              <span className="text-13 text-primary">{question.text}</span>
              <textarea
                value={verdict.answers[question.id] ?? ""}
                onChange={(event) =>
                  onChange({ ...verdict, answers: { ...verdict.answers, [question.id]: event.target.value } })
                }
                disabled={!editable}
                placeholder={t("zil_portal.scripts.answer_placeholder")}
                rows={1}
                maxLength={2000}
                className={TEXTAREA}
              />
            </label>
          ))}
        </section>
      )}

      {/* the references, open */}
      {references && (
        <section className="space-y-3">
          <h5 className="text-14 text-primary">{t("zil_portal.scripts.section.references")}</h5>
          {references.lines ? (
            <div className="text-13 leading-relaxed [overflow-wrap:anywhere] text-secondary">
              <VideoReferences
                lines={references.lines}
                withOthers
                reactions={verdict.reactions ?? {}}
                onReact={react}
              />
            </div>
          ) : (
            <div
              className="text-13 leading-relaxed [overflow-wrap:anywhere] text-secondary [&_a]:text-accent-primary [&_a]:underline [&_li]:ml-4 [&_li]:list-disc [&_p]:mb-2"
              dangerouslySetInnerHTML={{ __html: references.html }}
            />
          )}
        </section>
      )}

      {/* folded: how it will be shot */}
      {sections.length > 0 && (
        <div className="divide-y divide-subtle border-y border-subtle">
          {sections.map((section) => (
            <details key={section.id} className="group">
              <summary className="flex w-full cursor-pointer list-none items-center justify-between py-3 text-left text-14 text-primary [&::-webkit-details-marker]:hidden">
                <span className={cn(section.kind === "production" && "text-secondary")}>
                  {t(`zil_portal.scripts.section.${section.kind}`)}
                </span>
                <ChevronDown
                  className="size-4 text-tertiary transition-transform group-open:rotate-180"
                  aria-hidden="true"
                />
              </summary>
              <div
                className="pb-4 text-13 leading-relaxed [overflow-wrap:anywhere] text-secondary [&_a]:text-accent-primary [&_a]:underline [&_li]:ml-4 [&_li]:list-disc [&_p]:mb-2"
                dangerouslySetInnerHTML={{ __html: section.html }}
              />
            </details>
          ))}
        </div>
      )}
    </article>
  );
}
