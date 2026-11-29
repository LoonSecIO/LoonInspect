import { useEffect, useState } from "react";
import { apiRequest } from "@/config/api";
import { useLocale } from "@/i18n/LocaleContext";

interface Definition {
  label: string; reason: string | null; description: string | null; dataType: string | null;
  inputType: string | null; popupChoices: string[] | null; enabled: boolean | null; inventoryDisplayType: string | null;
}

export function DefinitionPanel({ attribute, raw }: { attribute: string; raw: string }) {
  const { t } = useLocale();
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
    [t.attributes.label, t.attributes.fieldLabels[attribute] ?? data.label],
    [w.reason, data.reason && (w.reasons[data.reason] ?? data.reason)],
  ] : [
    [w.description, data.description], [t.attributes.type, data.dataType && (t.attributes.types[data.dataType.toLowerCase()] ?? data.dataType)],
    [w.input, data.inputType && (w.inputs[data.inputType] ?? data.inputType)],
    ...(data.inputType === "POPUP" ? [[w.choices, data.popupChoices?.join(", ")]] : []),
    [w.enabled, data.enabled == null ? null : data.enabled ? t.scopeBar.yes : t.scopeBar.no],
    [t.attributes.section, data.inventoryDisplayType && (t.changes.sections[data.inventoryDisplayType.toLowerCase()] ?? data.inventoryDisplayType)],
  ]);
  return <section aria-label={w.definition} className="space-y-2">
    <h2 className="text-xl font-semibold">{w.definition}</h2>
    {failed ? <p role="alert">{w.definitionFailed}</p> : fields ? <dl>{fields.map(([label, value]) =>
      <div key={label} className="grid grid-cols-2 gap-2"><dt>{label}</dt><dd className="break-words">{value || t.attributes.unknown}</dd></div>
    )}</dl> : <p>{t.auth.loading}</p>}
  </section>;
}
