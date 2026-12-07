# React + TypeScript + Vite

This template provides a minimal setup to get React working in Vite with HMR and some ESLint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Expanding the ESLint configuration

If you are developing a production application, we recommend updating the configuration to enable type-aware lint rules:

```js
export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      // Other configs...

      // Remove tseslint.configs.recommended and replace with this
      tseslint.configs.recommendedTypeChecked,
      // Alternatively, use this for stricter rules
      tseslint.configs.strictTypeChecked,
      // Optionally, add this for stylistic rules
      tseslint.configs.stylisticTypeChecked,

      // Other configs...
    ],
    languageOptions: {
      parserOptions: {
        project: ['./tsconfig.node.json', './tsconfig.app.json'],
        tsconfigRootDir: import.meta.dirname,
      },
      // other options...
    },
  },
])

```

You can also install [eslint-plugin-react-x](https://npmx.dev/package/eslint-plugin-react-x) and [eslint-plugin-react-dom](https://npmx.dev/package/eslint-plugin-react-dom) for React-specific lint rules:

```js
// eslint.config.js
import reactX from 'eslint-plugin-react-x'
import reactDom from 'eslint-plugin-react-dom'

export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      // Other configs...
      // Enable lint rules for React
      reactX.configs['recommended-typescript'],
      // Enable lint rules for React DOM
      reactDom.configs.recommended,
    ],
    languageOptions: {
      parserOptions: {
        project: ['./tsconfig.node.json', './tsconfig.app.json'],
        tsconfigRootDir: import.meta.dirname,
      },
      // other options...
    },
  },
])

```

<!-- M6 ADDENDUM: 1e1dfabf78f7 -->
# Urban Threads Chat Widget

The M6 widget is a standalone React/Vite application embedded in a cross-origin iframe. The host storefront loads only `public/widget-loader.js` and passes a public widget installation key plus non-secret API/origin configuration.

## Local development

```bash
npm ci
npm run dev -- --host 127.0.0.1 --port 5173
```

Build the static widget bundle:

```bash
npm run build
npm run preview -- --host 127.0.0.1 --port 5173
```

The loader is available at `/widget-loader.js`. The iframe app reads the actual parent origin from `document.referrer` and sends it as `X-Widget-Host-Origin`; the Automation API validates both the widget origin and the host-site origin against the installation allowlist. The host origin is not trusted from a query parameter.

## Provisioning

Create a widget installation through the authenticated Automation API:

```http
POST /api/v1/organizations/{organization_id}/ai/widget-keys
Content-Type: application/json
X-CSRF-Token: <session-bound-csrf-token>

{
  "name": "Urban Threads Storefront",
  "allowed_origins": ["http://localhost:3001", "http://localhost:5173"]
}
```

The returned `public_key` is shown once. Configure it as `NEXT_PUBLIC_URBAN_THREADS_WIDGET_PUBLIC_KEY` in the Urban Threads Next.js app. It is an installation identifier, never a privileged credential.

The widget uses the M5 public session/history/message contracts and the M6 SSE endpoint. It stores the visitor token only in tab-scoped `sessionStorage`. If the SSE route is unavailable on an older API build (404/405), it falls back to the M5 synchronous message endpoint.

## Security boundary

The browser receives no Django service token, database URL, AI provider key, integration credential or platform session cookie. The iframe verifies message origin and source before accepting host messages. Its network requests use `credentials: omit`, visitor-session authentication, and the installation's exact allowed origins.

## M6 storefront installation

The storefront loads `public/widget-loader.js` from the configured widget origin
and passes the public widget installation key. The loader embeds the app in a
sandboxed iframe. The iframe derives its parent origin from `document.referrer`
(set by the loader's `referrerPolicy="origin"`) and sends that origin in
`X-Widget-Host-Origin`; it is not accepted as a query-string claim.

Configure the widget key allowlist with both the storefront's origin and the
iframe origin. The widget session token is kept in tab-scoped `sessionStorage`,
never in a URL or localStorage. The iframe app has no access to Django service
credentials or provider API keys. SSE is the primary message transport; the
M5 synchronous endpoint is retained as a compatibility fallback.
