// `stripTypeScriptTypes` (Node >= 22.13) is absent from @types/node 20, the side bar's floor: declared here for the
// build program only.
declare module 'node:module' {
  export function stripTypeScriptTypes(
    code: string,
    options?: { mode?: 'strip' | 'transform'; sourceMap?: boolean; sourceUrl?: string },
  ): string
}
