// The coordinator mod's session values ($.state). Routine Done messages the mod held (j549 D3) live in $.store
// (`heldDones:<project root>`), since a consumed message must outlive a restart; `heldDones` here is an older load's
// list, which the first read of a load moves to the store and empties. `at` in ms since the epoch.
export type CoordinatorHeldDone = { at: number; sender: string; body: string }
// j775 D1, the helper desk's conversation total: the last 500 agent ids seen (each once, a reload included) and their
// cost in input-equivalent tokens.
export type CoordinatorDesk = { ids: string[]; cost: number }

declare module 'claude-code' {
  interface PluginState {
    coordinator: { heldDones: CoordinatorHeldDone[]; desk: CoordinatorDesk }
  }
}
