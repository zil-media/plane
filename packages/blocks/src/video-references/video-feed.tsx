/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { CSSProperties, MouseEvent } from "react";
import { useCallback, useEffect, useEffectEvent, useRef, useState } from "react";
import { Dialog } from "@base-ui/react/dialog";
import { ChevronDown, ChevronUp, ExternalLink, LoaderCircle, Play, Volume2, VolumeX, X } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
import type { TVideoEmbed } from "@plane/utils";
import { cn } from "@plane/utils";
// local imports
import { messageOf, remoteOf } from "./player";
import type { TPlayerCommand } from "./player";
import { EMOJI, PROVIDER_NAME, VIDEO_REACTIONS, stillness, usePoster } from "./shared";
import type { TReference, TVideoReaction } from "./shared";

/** What goes over a video: it reads on a light one and on black. */
const OVER = "bg-black/45 text-on-color ring-1 ring-white/25 backdrop-blur-sm";
const ROUND =
  "grid size-10 flex-shrink-0 place-items-center rounded-full bg-black/45 text-on-color ring-1 ring-white/25 backdrop-blur-sm transition-transform hover:scale-110 active:scale-95 disabled:pointer-events-none disabled:opacity-30";
/** Two taps this close are one: "me encanta", like on the phone. */
const DOUBLE_TAP = 280;
/** Without a word from a player in this long, it may not play here: it is said, and it can still come. */
const PATIENCE = 12_000;

/** Instagram's embed is a card: the video goes under its header, whole inside a box of up to 4:5. */
const CARD = { header: 54, footer: 320, tallest: 1.25 };

/** The iframe placed so that only the video of the card is seen, filling its place (`ratio`: height by width). */
const onlyVideo = (ratio: number): CSSProperties => {
  const wider = Math.max(1, ratio / CARD.tallest);
  return {
    top: -CARD.header,
    left: `${-50 * (wider - 1)}%`,
    width: `${100 * wider}%`,
    height: `calc(100% + ${CARD.header + CARD.footer}px)`,
  };
};

/** The emoji going up over the video when it is chosen. */
function Burst({ emoji, onDone }: { emoji: string; onDone: () => void }) {
  const span = useRef<HTMLSpanElement>(null);
  const done = useEffectEvent(onDone);
  useEffect(() => {
    const motion = span.current?.animate(
      stillness()
        ? [{ opacity: 1 }, { opacity: 0 }]
        : [
            { transform: "scale(0.4)", opacity: 0 },
            { transform: "scale(1.15)", opacity: 1, offset: 0.25 },
            { transform: "scale(1)", opacity: 1, offset: 0.6 },
            { transform: "translateY(-90px) scale(0.9)", opacity: 0 },
          ],
      { duration: 900, easing: "ease-out", fill: "forwards" }
    );
    if (motion) motion.onfinish = () => done();
    return () => motion?.cancel();
  }, []);
  return (
    <span className="pointer-events-none absolute inset-0 z-[2] grid place-items-center" aria-hidden="true">
      <span ref={span} className="text-[96px] leading-none">
        {emoji}
      </span>
    </span>
  );
}

type SlideProps = {
  video: TVideoEmbed;
  number: number;
  active: boolean;
  sound: boolean;
  onSound: (sound: boolean) => void;
  reaction?: TVideoReaction;
  onReact?: (reaction: TVideoReaction | null) => void;
};

/** One reference filling the screen. Only the one being seen has its player: the others are their cover. */
function Slide({ video, number, active, sound, onSound, reaction, onReact }: SlideProps) {
  const { t, currentLocale } = useTranslation();
  const card = video.provider === "instagram";
  // what is written with `/p/` can be a square: its cover says
  const [ratio, setRatio] = useState(video.vertical ? 16 / 9 : 9 / 16);
  const poster = usePoster(video);
  const slide = useRef<HTMLElement>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  // the player starts with the sound as it was; from there it is told
  const [remote, setRemote] = useState(() => remoteOf(video, sound));
  const [loaded, setLoaded] = useState(false);
  const [paused, setPaused] = useState(false);
  const [failed, setFailed] = useState(false);
  const [silent, setSilent] = useState(false);
  const [burst, setBurst] = useState<{ emoji: string; id: number } | null>(null);
  const name = PROVIDER_NAME[video.provider];

  const say = useCallback(
    (command: TPlayerCommand) =>
      remote && frame.current?.contentWindow?.postMessage(remote.say(command), remote.origin),
    [remote]
  );
  const silence = useRef<number | undefined>(undefined);
  const onNews = useEffectEvent((event: MessageEvent) => {
    if (!remote || event.source !== frame.current?.contentWindow) return;
    const message = messageOf(event.data);
    if (!message) return;
    window.clearTimeout(silence.current);
    setSilent(false);
    const news = remote.read(message);
    if (news === "ready") {
      say(sound ? "unmute" : "mute");
      say("play");
    } else if (news === "playing" || news === "paused") setPaused(news === "paused");
    else if (news === "blocked") {
      // the browser wants a touch before any sound: it goes on without it
      onSound(false);
      say("mute");
      say("play");
    } else if (news === "failed") setFailed(true);
  });
  const onSilence = useEffectEvent(() => {
    // the ones that aren't told anything don't answer either: that they loaded is enough
    if (remote || !loaded) setSilent(true);
  });
  const startOver = useEffectEvent(() => {
    setRemote(remoteOf(video, sound));
    setLoaded(false);
    setPaused(false);
    setFailed(false);
    setSilent(false);
  });
  useEffect(() => {
    if (!active) return;
    startOver();
    silence.current = window.setTimeout(() => onSilence(), PATIENCE);
    window.addEventListener("message", onNews);
    // what had the focus in the one before went with it
    if (document.activeElement === document.body) slide.current?.focus({ preventScroll: true });
    return () => {
      window.clearTimeout(silence.current);
      window.removeEventListener("message", onNews);
    };
  }, [active]);
  useEffect(() => {
    if (active && loaded) say(sound ? "unmute" : "mute");
  }, [active, loaded, sound, say]);

  // some players take the focus when they start, and with it the arrows and Escape: it comes back
  useEffect(() => {
    if (!active || (!remote && !card)) return;
    const back = () =>
      window.setTimeout(() => {
        if (document.activeElement === frame.current) slide.current?.focus({ preventScroll: true });
      });
    window.addEventListener("blur", back);
    return () => window.removeEventListener("blur", back);
  }, [active, remote, card]);

  const reactedAt = useRef(0);
  const react = (value: TVideoReaction) => {
    if (!onReact) return;
    // two quick touches on the same one mean it twice, not that they changed their mind
    if (reaction === value && Date.now() - reactedAt.current < 600) return;
    reactedAt.current = Date.now();
    onReact(reaction === value ? null : value);
    if (reaction !== value) setBurst({ emoji: EMOJI[value], id: Date.now() });
  };
  const toggle = () => {
    say(paused ? "play" : "pause");
    setPaused(!paused);
  };
  const tap = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(tap.current), []);
  const onTap = (event: MouseEvent) => {
    // from the keyboard there are no double touches
    if (event.detail === 0) return toggle();
    if (tap.current !== undefined) {
      window.clearTimeout(tap.current);
      tap.current = undefined;
      if (onReact && reaction !== "fire") react("fire");
      else if (onReact) setBurst({ emoji: EMOJI.fire, id: Date.now() });
      return;
    }
    tap.current = window.setTimeout(() => {
      tap.current = undefined;
      toggle();
    }, DOUBLE_TAP);
  };
  // Space pauses, like in any player
  const onKey = useEffectEvent((event: KeyboardEvent) => {
    if (event.key !== " " || !remote || (event.target as Element | null)?.closest("button, a")) return;
    event.preventDefault();
    toggle();
  });
  useEffect(() => {
    if (!active) return;
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active]);

  return (
    <section
      ref={slide}
      tabIndex={-1}
      aria-label={`${name} ${number}`}
      // only the one being seen is there for the keyboard and the readers
      inert={!active}
      className="[container-type:size] relative flex h-full snap-start snap-always items-center justify-center overflow-hidden outline-none"
    >
      {poster && (
        <img
          src={poster}
          alt=""
          referrerPolicy="no-referrer"
          className="absolute inset-0 size-full scale-110 object-cover opacity-30 blur-2xl"
        />
      )}
      <div className="md:relative">
        <div
          style={{ "--ratio": ratio, aspectRatio: 1 / ratio } as CSSProperties}
          // as big as it fits, whole; on a computer it leaves room for what is beside it
          className="relative w-[min(100cqw,calc(100cqh/var(--ratio)))] overflow-hidden bg-black md:w-[min(1100px,calc(100cqw-20rem),calc((100cqh-3rem)/var(--ratio)))] md:rounded-lg"
        >
          {poster && (
            <img
              src={poster}
              alt=""
              referrerPolicy="no-referrer"
              onLoad={({ currentTarget: { naturalWidth, naturalHeight } }) =>
                card && naturalWidth > 0 && setRatio(naturalHeight / naturalWidth)
              }
              className="absolute inset-0 size-full object-cover"
            />
          )}
          {active && !failed && (
            <iframe
              ref={frame}
              src={remote?.src ?? (card ? `${video.src}?hl=${currentLocale}` : video.src)}
              title={`${name} ${number}`}
              tabIndex={remote ? -1 : undefined}
              onLoad={() => {
                setLoaded(true);
                setSilent(false);
                window.clearTimeout(silence.current);
                if (remote) silence.current = window.setTimeout(() => onSilence(), PATIENCE);
                for (const greeting of remote?.greet ?? [])
                  frame.current?.contentWindow?.postMessage(greeting, remote?.origin ?? "*");
              }}
              style={card ? onlyVideo(ratio) : undefined}
              className={cn(
                "absolute max-w-none transition-opacity duration-300",
                !card && "inset-0 size-full",
                loaded ? "opacity-100" : "opacity-0"
              )}
              allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
              allowFullScreen
              referrerPolicy="strict-origin-when-cross-origin"
              // the players are other sites (Instagram, YouTube…): none plays without its own origin, and being
              // another origin it can't reach the page or lift the sandbox
              // oxlint-disable-next-line react/iframe-missing-sandbox
              sandbox="allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-presentation"
            />
          )}
          {(failed || silent) && (
            <p className="absolute top-1/2 right-20 left-6 z-[1] -translate-y-1/2 rounded-lg bg-black/70 p-4 text-center text-14 md:right-6">
              {t("zil_video.failed", { provider: name })}
            </p>
          )}
          {/* over the player: a swipe goes on to the next one instead of staying in it */}
          {remote && !failed && (
            <button
              type="button"
              onClick={onTap}
              aria-label={t(paused ? "zil_video.play" : "zil_video.pause")}
              className="absolute inset-0 z-[1] grid place-items-center outline-none"
            >
              {paused && (
                <span className="grid size-16 animate-fade-in place-items-center rounded-full bg-black/45 text-on-color">
                  <Play className="size-7 translate-x-0.5 fill-current" aria-hidden="true" />
                </span>
              )}
            </button>
          )}
          {active && !loaded && !failed && !silent && (
            <span className="pointer-events-none absolute inset-0 z-[1] grid place-items-center">
              <LoaderCircle className="size-8 animate-spin text-on-color" aria-hidden="true" />
            </span>
          )}
          {burst && <Burst key={burst.id} emoji={burst.emoji} onDone={() => setBurst(null)} />}
        </div>

        {/* what they think of it, at hand of the thumb */}
        <div className="absolute right-1 bottom-24 z-[2] flex flex-col items-center gap-2.5 md:right-auto md:bottom-6 md:left-full md:ml-4 [@media(max-height:560px)]:bottom-3 [@media(max-height:560px)]:gap-1">
          {onReact
            ? VIDEO_REACTIONS.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => react(item.key)}
                  aria-pressed={reaction === item.key}
                  aria-label={t(`zil_video.reaction.${item.key}`)}
                  className={cn(
                    "group flex w-16 flex-col items-center gap-0.5 text-10 font-medium whitespace-nowrap text-on-color transition-opacity",
                    reaction && reaction !== item.key && "opacity-60 hover:opacity-100"
                  )}
                >
                  <span
                    className={cn(
                      "grid size-10 place-items-center rounded-full text-24 transition-transform group-hover:scale-110 group-active:scale-90",
                      reaction === item.key ? "scale-110 bg-accent-primary" : OVER
                    )}
                  >
                    {item.emoji}
                  </span>
                  <span className="[text-shadow:0_1px_3px_rgb(0_0_0/0.9)] [@media(max-height:560px)]:hidden">
                    {t(`zil_video.reaction.${item.key}`)}
                  </span>
                </button>
              ))
            : reaction && (
                <span className="flex w-14 flex-col items-center gap-0.5 text-center text-10 font-medium text-on-color">
                  <span className={cn("grid size-10 place-items-center rounded-full text-24", OVER)}>
                    {EMOJI[reaction]}
                  </span>
                  {t("zil_video.client_reacted", { reaction: t(`zil_video.reaction.${reaction}`) })}
                </span>
              )}
        </div>
      </div>

      <a
        href={video.url}
        target="_blank"
        rel="noopener noreferrer"
        className={cn(
          "absolute bottom-5 left-4 z-[2] inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-12 hover:underline",
          OVER
        )}
      >
        <ExternalLink className="size-3" aria-hidden="true" />
        {t("zil_video.open_on", { provider: name })}
      </a>
    </section>
  );
}

type Props = {
  videos: TReference[];
  /** the one it opens on, or null while closed */
  start: number | null;
  onClose: () => void;
  reactions: Record<string, TVideoReaction>;
  onReact?: (link: string, reaction: TVideoReaction | null) => void;
};

/**
 * The references one under the other, like a feed: each fills the screen and starts by itself, a swipe (or
 * the wheel, or an arrow) goes on to the next, a touch pauses, two say "me encanta", and the emojis are at
 * hand of the thumb.
 */
export function VideoFeed({ videos, start, onClose, reactions, onReact }: Props) {
  const { t } = useTranslation();
  const scroller = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState(start ?? 0);
  // a browser starts nothing with sound by itself; once they turn it on it stays for the rest
  const [sound, setSound] = useState(false);
  const open = start !== null;
  // on opening: on the one that was picked
  const onBox = useCallback(
    (box: HTMLDivElement | null) => {
      scroller.current = box;
      if (!box) return;
      box.scrollTop = (start ?? 0) * box.clientHeight;
      setAt(start ?? 0);
    },
    [start]
  );
  // Back closes this and stays on the script, like on any phone: it has its own step in the history
  const close = () => {
    // closed here and not on the way back: a player can have added steps of its own
    onClose();
    if (window.history.state?.videoFeed) window.history.back();
  };
  const onBack = useEffectEvent(onClose);
  useEffect(() => {
    if (!open) return;
    if (!window.history.state?.videoFeed) window.history.pushState({ ...window.history.state, videoFeed: true }, "");
    const leave = () => onBack();
    window.addEventListener("popstate", leave);
    return () => window.removeEventListener("popstate", leave);
  }, [open]);
  const end = useRef<HTMLElement>(null);
  const atEnd = at === videos.length;
  useEffect(() => {
    if (atEnd && document.activeElement === document.body) end.current?.focus({ preventScroll: true });
  }, [atEnd]);
  const last = onReact ? videos.length : videos.length - 1;
  const go = (to: number) => {
    const box = scroller.current;
    if (box)
      box.scrollTo({
        top: Math.min(Math.max(to, 0), last) * box.clientHeight,
        behavior: stillness() ? "auto" : "smooth",
      });
  };
  const onKey = useEffectEvent((event: KeyboardEvent) => {
    if (event.key === "Escape") {
      // it closes only this, not what is under it, wherever the focus is
      event.stopImmediatePropagation();
      close();
      return;
    }
    const step = { ArrowDown: 1, PageDown: 1, ArrowUp: -1, PageUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    go(at + step);
  });
  useEffect(() => {
    if (!open) return;
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [open]);
  // turning the phone changes the height of each one: it stays on the same
  const keepPlace = useEffectEvent(() => {
    const box = scroller.current;
    if (box) box.scrollTop = at * box.clientHeight;
  });
  useEffect(() => {
    if (!open) return;
    window.addEventListener("resize", keepPlace);
    return () => window.removeEventListener("resize", keepPlace);
  }, [open]);

  const reacted = videos.filter((video) => reactions[video.line]).length;
  const pending = videos.findIndex((video) => !reactions[video.line]);
  const current = videos[at];
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) close();
      }}
    >
      <Dialog.Portal>
        <Dialog.Popup className="fixed inset-0 z-50 animate-fade-in bg-black text-on-color outline-none motion-reduce:animate-none">
          <Dialog.Title className="sr-only">{t("zil_video.title")}</Dialog.Title>
          <div
            ref={onBox}
            onScroll={(event) => {
              const { scrollTop, clientHeight } = event.currentTarget;
              setAt(Math.round(scrollTop / clientHeight));
            }}
            className="h-full snap-y snap-mandatory overflow-y-auto overscroll-contain [scrollbar-width:none]"
          >
            {videos.map((video, index) => (
              <Slide
                key={video.src}
                video={video}
                number={index + 1}
                active={index === at}
                sound={sound}
                onSound={setSound}
                reaction={reactions[video.line]}
                onReact={onReact && ((reaction) => onReact(video.line, reaction))}
              />
            ))}
            {onReact && (
              <section
                ref={end}
                tabIndex={-1}
                inert={!atEnd}
                className="flex h-full snap-start snap-always flex-col items-center justify-center gap-5 px-6 text-center outline-none"
              >
                <p className="text-24 font-medium">{t("zil_video.end_title")}</p>
                <p className="text-14">
                  {reacted === videos.length
                    ? t("zil_video.all_reacted")
                    : t("zil_video.end_pending", { count: videos.length - reacted })}
                </p>
                <div className="flex flex-wrap justify-center gap-2">
                  {pending >= 0 && (
                    <button
                      type="button"
                      onClick={() => go(pending)}
                      className={cn("rounded-full px-5 py-2.5 text-14 font-medium", OVER)}
                    >
                      {t("zil_video.see_pending")}
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={close}
                    className="rounded-full bg-accent-primary px-5 py-2.5 text-14 font-medium"
                  >
                    {t("zil_video.back")}
                  </button>
                </div>
              </section>
            )}
          </div>

          {/* always there: where they are, the sound and the way out */}
          <div className="pointer-events-none absolute inset-x-0 top-0 z-[3] flex items-center justify-between gap-3 p-3">
            <button type="button" onClick={close} aria-label={t("close")} className={cn(ROUND, "pointer-events-auto")}>
              <X className="size-5" />
            </button>
            {current && (
              <span className={cn("rounded-full px-3 py-1.5 text-12 font-medium tabular-nums", OVER)}>
                {t("zil_video.position", { current: at + 1, total: videos.length })}
              </span>
            )}
            {current && remoteOf(current, sound) ? (
              <button
                type="button"
                onClick={() => setSound(!sound)}
                aria-pressed={sound}
                aria-label={t(sound ? "zil_video.mute" : "zil_video.unmute")}
                className={cn(
                  "pointer-events-auto flex h-10 items-center gap-2 rounded-full text-12 font-medium",
                  OVER,
                  sound ? "w-10 justify-center" : "px-4"
                )}
              >
                {sound ? <Volume2 className="size-5" /> : <VolumeX className="size-5" />}
                {!sound && t("zil_video.unmute")}
              </button>
            ) : (
              <span className="size-10" />
            )}
          </div>
          <div className="absolute top-1/2 right-6 z-[3] hidden -translate-y-1/2 flex-col gap-2 md:flex">
            <button
              type="button"
              onClick={() => go(at - 1)}
              disabled={at === 0}
              aria-label={t("zil_video.previous")}
              className={ROUND}
            >
              <ChevronUp className="size-5" />
            </button>
            <button
              type="button"
              onClick={() => go(at + 1)}
              disabled={at >= last}
              aria-label={t("zil_video.next")}
              className={ROUND}
            >
              <ChevronDown className="size-5" />
            </button>
          </div>
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
