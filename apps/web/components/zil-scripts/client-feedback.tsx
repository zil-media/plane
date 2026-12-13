/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { MessageSquare } from "lucide-react";
// plane imports
import { useTranslation } from "@plane/i18n";
// services
import type { TZilScript } from "@/services/zil-scripts.service";

/**
 * What the client asked for on the copy they reviewed, read next to the script being fixed: the
 * passage they quoted with their comment, and their answers to the script's questions.
 */
export function ZilClientFeedback({ script }: { script: TZilScript }) {
  const { t } = useTranslation();
  const feedback = script.client_feedback;
  if (!feedback || (feedback.comments.length === 0 && feedback.answers.length === 0)) return null;
  return (
    <section className="space-y-2 rounded-md border border-subtle bg-layer-1 p-4">
      <h3 className="flex items-center gap-1.5 text-13 font-medium text-primary">
        <MessageSquare className="size-4" aria-hidden="true" />
        {t("zil_scripts.client_said_title", { version: feedback.version ?? script.version })}
      </h3>
      {feedback.comments.map((comment) => {
        const part = script.parts.find((item) => item.id === comment.part_id);
        return (
          <p key={`${comment.part_id}-${comment.quote}-${comment.text}`} className="text-13 break-words text-secondary">
            {part?.label && <span className="text-11 text-tertiary">{part.label} · </span>}
            <span className="font-medium text-primary">«{comment.quote}»</span> {comment.text}
          </p>
        );
      })}
      {feedback.answers.length > 0 && (
        <div className="space-y-1">
          <h4 className="text-12 text-tertiary">{t("zil_scripts.client_answers_title")}</h4>
          {feedback.answers.map((answer) => (
            <p key={answer.question} className="text-13 break-words text-secondary">
              <span className="font-medium text-primary">{answer.question}</span> {answer.answer}
            </p>
          ))}
        </div>
      )}
    </section>
  );
}
