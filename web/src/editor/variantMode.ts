// D-068: which variant the editor is editing (null = the Short). Panels that ask the server about
// "the edit" (meme / audio suggestions, music analysis, preview) add `?variant_id=` so the answer
// is about the variant as it renders.
import { createContext, useContext } from "react";

export const VariantCtx = createContext<string | null>(null);

export function useVariantQuery(): string {
  const id = useContext(VariantCtx);
  return id ? `?variant_id=${encodeURIComponent(id)}` : "";
}
