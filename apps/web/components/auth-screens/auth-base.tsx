/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import React from "react";
import Link from "next/link";
import { PlaneLockup } from "@plane/blocks/icons";
import { OPS_SLOGAN } from "@plane/constants";
import heaven from "@/app/assets/auth/heaven.webp?url";
import { AuthRoot } from "@/components/account/auth-forms/auth-root";
import { EAuthModes } from "@/helpers/authentication.helper";
import { AuthGradient } from "./auth-gradient";
import { AuthHeader } from "./header";
import { ZilWorkspaceSignIn } from "./zil-workspace-sign-in";

type AuthBaseProps = {
  authType: EAuthModes;
};

export function AuthBase({ authType }: AuthBaseProps) {
  // Ops authenticates exclusively through Zil Workspace SSO. For sign-in we
  // replace the native credential form with the Workspace SSO panel (identity
  // is never collected here). Other modes keep the default form.
  const isSignIn = authType === EAuthModes.SIGN_IN;
  return (
    <div className="relative flex h-screen w-screen overflow-hidden bg-canvas">
      {/* Animated brand orb gradient behind everything */}
      <AuthGradient />

      {/* Left — branding panel (desktop only): the heavens open and there is Zil. The painting is the same in
          both themes, so what goes on its light is always black. */}
      <div className="relative z-10 hidden w-1/2 flex-col items-center justify-center overflow-hidden p-12 text-black lg:flex xl:p-16">
        <img src={heaven} alt="" className="absolute inset-0 size-full object-cover" />
        <Link href="/" className="relative flex flex-shrink-0 items-center gap-3">
          <PlaneLockup height={40} width={71} />
          <span className="text-h2-medium">Ops</span>
        </Link>
        <p className="relative mt-4 text-h5-medium">{OPS_SLOGAN}</p>
      </div>

      {/* Right — form panel. Glass surface that adapts to the active theme. */}
      <div className="relative z-10 flex h-full w-full flex-col overflow-y-auto border-subtle bg-surface-1/80 px-8 pt-6 pb-10 backdrop-blur-xl sm:px-12 lg:w-1/2 lg:border-l">
        {isSignIn ? (
          <ZilWorkspaceSignIn />
        ) : (
          <>
            <AuthHeader type={authType} />
            <AuthRoot authMode={authType} />
          </>
        )}
      </div>
    </div>
  );
}
