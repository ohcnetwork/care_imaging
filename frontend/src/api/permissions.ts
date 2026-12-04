import type { Order, OrderPermission } from "./types";

/** Resource-specific denial always wins over a broader facility capability. */
export function hasOrderPermission(
  order: Order,
  global: Record<string, boolean> | undefined,
  permission: OrderPermission,
): boolean {
  return order.permissions?.[permission] ?? global?.[permission] ?? false;
}

/** Older pinned runtimes supplied only modality; never infer one from a title. */
export function hasConfiguredProtocol(order: Order): boolean {
  return order.protocol_configured ?? Boolean(order.modality.trim());
}
