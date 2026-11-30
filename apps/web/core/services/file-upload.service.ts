/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import type { AxiosRequestConfig } from "axios";
import { isCancel } from "axios";
// services
import { APIService } from "@/services/api.service";

export class FileUploadService extends APIService {
  private abortController: AbortController | undefined;

  constructor() {
    super("");
  }

  async uploadFile(
    url: string,
    data: FormData,
    uploadProgressHandler?: AxiosRequestConfig["onUploadProgress"]
  ): Promise<void> {
    this.abortController = new AbortController();
    return this.post(url, data, {
      headers: {
        "Content-Type": "multipart/form-data",
      },
      signal: this.abortController.signal,
      withCredentials: false,
      onUploadProgress: uploadProgressHandler,
    })
      .then((response) => response?.data)
      .catch((error) => {
        if (isCancel(error)) {
          console.log(error.message);
        } else {
          // a network or CORS failure has no response: keep the original error instead of throwing undefined
          throw error?.response?.data ?? error;
        }
      });
  }

  cancelUpload() {
    this.abortController?.abort();
  }
}
