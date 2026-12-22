# Third-party notices

SISAL itself is covered by [LICENSE](LICENSE). The material below was made by others and keeps its own license.

## Included in this repository

| Material | Where | License |
|---|---|---|
| shadcn/ui components, some of them adapted | `web/frontend/src/components/ui/`, `web/frontend/src/hooks/use-mobile.ts`, `web/frontend/src/lib/utils.ts` | MIT, Copyright (c) 2023 shadcn |
| Vite project template, including the icon | `web/frontend/public/favicon.svg`, `web/frontend/README.md` and the starting point for the config files in `web/frontend/` | MIT, Copyright (c) 2019-present, VoidZero Inc. and Vite contributors |

Both use the MIT License:

```
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Installed separately

These direct dependencies are not stored in this repository. `pip` and `npm` download them, each with its own license text. A built copy of SISAL, such as a container image or the compiled frontend, contains many of them and must be passed on together with their license texts.

| License | Python | Frontend |
|---|---|---|
| MIT | FastAPI, Pydantic, argon2-cffi, PyOTP | React, React Router, Radix UI, Tailwind CSS, @simplewebauthn/browser, clsx, input-otp, tailwind-merge, tw-animate-css |
| BSD-3-Clause | Starlette, Uvicorn, webauthn | |
| BSD | segno | |
| Apache-2.0 | tzdata | class-variance-authority |
| Apache-2.0 or BSD-3-Clause | cryptography | |
| MIT-CMU | Pillow | |
| ISC | | lucide-react |
| LGPL-3.0-only | psycopg, psycopg-binary, psycopg-pool | |
| OFL-1.1 | | Barlow and Barlow Condensed fonts, Copyright 2017 The Barlow Project Authors |

The full list of frontend packages, including indirect ones, is in `web/frontend/package-lock.json`.
