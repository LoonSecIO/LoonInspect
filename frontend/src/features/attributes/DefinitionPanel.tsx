import { attributeText } from "./attributeText";
import { useEffect, useState } from "react";
import { useHasPermission } from "@/features/auth/store";
import { PERMISSIONS } from "@/features/auth/types";
import { apiRequest } from "@/config/api";
import { useLocale } from "@/i18n/LocaleContext";

interface Definition {
  label: string; reason: string | null; description: string | null; dataType: string | null;
  inputType: string | null; popupChoices: string[] | null; enabled: boolean | null; inventoryDisplayType: string | null;
}

function ScriptBody({ attribute }: { attribute: string }) {
  const w = useLocale().t.attributeDetail;
  const [shown, setShown] = useState(false);
  const [body, setBody] = useState<string>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!shown) return;
    const controller = new AbortController();
    apiRequest<string>("/attributes/" + encodeURIComponent(attribute) + "/script", {signal: controller.signal, cache: "no-store"})
      .then(text => { if (!controller.signal.aborted) setBody(text); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [attribute, shown]);
  return <div><button type="button" className="underline" onClick={() => {
    setBody(undefined); setFailed(false); setShown(!shown);
  }}>{shown ? w.hideScript : w.showScript}</button>
    {shown && (failed ? <p role="alert">{w.scriptFailed}</p> :
      body === "" ? <p>{w.emptyScript}</p> : body !== undefined && <pre className="overflow-auto">{body}</pre>)}</div>;
}

export function DefinitionPanel({ attribute, raw }: { attribute: string; raw: string }) {
  const { t } = useLocale();
  const allowed = useHasPermission(PERMISSIONS.CONNECTION_WRITE);
  const w = t.attributeDetail;
  const [data, setData] = useState<Definition>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    apiRequest<Definition>("/attributes/" + encodeURIComponent(attribute) + "?" + new URLSearchParams({deviceScope: raw}),
      {signal: controller.signal}).then(result => { if (!controller.signal.aborted) setData(result); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [attribute, raw]);
  const fields = data && (attribute.startsWith("field:") ? [
    [t.attributes.label, attributeText(t.attributes.fieldLabels, attribute, data.label)],
    [w.reason, data.reason && attributeText(w.reasons, data.reason)],
  ] : [
    [w.description, data.description], [t.attributes.type, data.dataType && attributeText(t.attributes.types, data.dataType.trim().toLowerCase(), data.dataType)],
    [w.input, data.inputType && attributeText(w.inputs, data.inputType.trim().toUpperCase(), data.inputType)],
    ...(data.inputType?.trim().toUpperCase() === "POPUP" ? [[w.choices, data.popupChoices?.join(", ")]] : []),
    [w.enabled, data.enabled == null ? null : data.enabled ? t.scopeBar.yes : t.scopeBar.no],
    [t.attributes.section, data.inventoryDisplayType && attributeText(t.changes.sections, data.inventoryDisplayType.trim().toLowerCase(), data.inventoryDisplayType)],
  ]);
  return <section aria-label={w.definition} className="space-y-2">
    <h2 className="text-xl font-semibold">{w.definition}</h2>
    {failed ? <p role="alert">{w.definitionFailed}</p> : fields ? <dl>{fields.map(([label, value]) =>
      <div key={label} className="grid grid-cols-2 gap-2"><dt>{label}</dt><dd className="break-words">{value || t.attributes.unknown}</dd></div>
    )}</dl> : <p>{t.auth.loading}</p>}
    {data?.inputType?.trim().toUpperCase() === "SCRIPT" && (allowed ? <ScriptBody attribute={attribute} /> : <p>{w.scriptPermission}</p>)}
  </section>;
}
