import type { SpViewerAnalysis, SpViewerOutputColumn } from "@/lib/types";

function escapeHtml(value: unknown) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function searchText(column: SpViewerOutputColumn) {
  return [
    column.output_name,
    column.data_type,
    column.kind,
    column.evidence,
    column.expression,
    ...column.source_columns.flatMap((source) => [
      source.database,
      source.schema,
      source.table,
      source.column,
    ]),
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

function evidenceLabel(value: string) {
  if (value === "database_verified") return "Database verified";
  if (value === "statically_resolved") return "Statically resolved";
  return "Unresolved";
}

export function buildSpViewerHtml(analysis: SpViewerAnalysis) {
  const diagnostics = analysis.diagnostics
    .map(
      (item) => `<li class="${escapeHtml(item.severity)}"><strong>${escapeHtml(
        item.code
      )}</strong> — ${escapeHtml(item.message)}${
        item.remediation ? `<br><small>${escapeHtml(item.remediation)}</small>` : ""
      }</li>`
    )
    .join("");
  const resultSets = analysis.result_sets
    .map((result, resultIndex) => {
      const rows = result.output_columns
        .map((column) => {
          const sources = column.source_columns.length
            ? column.source_columns
                .map(
                  (source) =>
                    `<span class="pill">${escapeHtml(
                      [source.database, source.schema, source.table, source.column]
                        .filter(Boolean)
                        .join(".")
                    )}</span>`
                )
                .join(" ")
            : '<span class="pill muted">No proven source</span>';
          const via = column.via_intermediates?.length
            ? `<br><small>Via ${escapeHtml(column.via_intermediates.join(", "))}; original source shown above</small>`
            : "";
          return `<tr data-search="${escapeHtml(searchText(column))}" data-kind="${escapeHtml(
            column.kind
          )}" data-evidence="${escapeHtml(column.evidence)}">
            <td>${column.ordinal}</td>
            <td><strong>${escapeHtml(column.output_name)}</strong><br><small>${escapeHtml(
              column.formula_summary
            )}</small></td>
            <td><span class="pill">${escapeHtml(column.kind)}</span></td>
            <td>${sources}${via}</td>
            <td><code>${escapeHtml(column.expression)}</code></td>
            <td>${escapeHtml(column.data_type ?? "Unknown")}</td>
            <td><span class="status ${escapeHtml(column.evidence)}">${escapeHtml(
              evidenceLabel(column.evidence)
            )}</span></td>
          </tr>`;
        })
        .join("");
      const joins = result.joins
        .map(
          (join) => `<div class="logic"><strong>${escapeHtml(join.join_type)} ${escapeHtml(
            join.right_source
          )}</strong><span class="status ${escapeHtml(join.evidence)}">${escapeHtml(
            evidenceLabel(join.evidence)
          )}</span>${join.condition ? `<code>${escapeHtml(join.condition)}</code>` : ""}</div>`
        )
        .join("");
      return `<section class="result-set">
        <h2>${escapeHtml(result.title)}</h2>
        <p class="path">${escapeHtml(result.path)} · ${escapeHtml(evidenceLabel(result.evidence))}</p>
        <div class="toolbar">
          <input class="column-search" placeholder="Search output, source, type, expression…" aria-label="Search columns" />
          <input class="kind-filter" list="kind-options-${resultIndex}" placeholder="All kinds" aria-label="Search or filter by kind" autocomplete="off" />
          <datalist id="kind-options-${resultIndex}"><option value="direct"></option><option value="derived"></option><option value="aggregate"></option><option value="constant"></option><option value="variable"></option><option value="unknown"></option></datalist>
          <input class="evidence-filter" list="evidence-options-${resultIndex}" placeholder="All evidence" aria-label="Search or filter by evidence" autocomplete="off" />
          <datalist id="evidence-options-${resultIndex}"><option value="database_verified">Database verified</option><option value="statically_resolved">Statically resolved</option><option value="unresolved">Unresolved</option></datalist>
          <button class="clear-filter" type="button">Clear</button>
          <span class="match-count">${result.output_columns.length} of ${result.output_columns.length} columns</span>
        </div>
        ${result.output_columns.length === 0
          ? '<p class="empty-output">No output columns exist in this result path.</p>'
          : `<div class="table-wrap"><table><thead><tr><th>#</th><th>Output</th><th>Kind</th><th>Source</th><th>Expression</th><th>Type</th><th>Evidence</th></tr></thead><tbody>${rows}</tbody></table><p class="no-match" hidden>No matching columns.</p></div>`}
        ${joins ? `<h3>Join logic</h3>${joins}` : ""}
      </section>`;
    })
    .join("");
  const allJoins = (analysis.joins ?? analysis.result_sets.flatMap((result) => result.joins))
    .map((join) => `<div class="logic"><strong>${escapeHtml(join.join_type)} ${escapeHtml(join.right_source)}</strong>
      <small>${escapeHtml(join.owner_procedure || `${analysis.object.schema}.${analysis.object.name}`)} · ${escapeHtml(join.statement_kind || "select")} · ${escapeHtml(join.path || "Always")}</small>
      ${join.condition ? `<code>${escapeHtml(join.condition)}</code>` : ""}</div>`).join("");

  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${escapeHtml(analysis.object.schema)}.${escapeHtml(analysis.object.name)} SP Viewer</title>
<style>
:root{font-family:Inter,Segoe UI,Arial,sans-serif;color:#172033;background:#f3f6fa}*{box-sizing:border-box}body{margin:0}header{padding:24px 30px;background:#0f172a;color:#fff}header h1{margin:0 0 8px;font-size:24px}.meta,.path,small{color:#64748b}.meta{color:#cbd5e1;font-size:13px;display:flex;gap:14px;flex-wrap:wrap}main{padding:24px 30px}.summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}.card,.result-set,.diagnostics{background:#fff;border:1px solid #dbe3ee;border-radius:10px;padding:16px}.card strong{display:block;font-size:25px}.banner{margin:16px 0;padding:12px;border-radius:8px;background:#e0f2fe;border:1px solid #7dd3fc}.partial{background:#fff7ed;border-color:#fdba74}.failed{background:#fef2f2;border-color:#fca5a5}.result-set,.diagnostics{margin-top:18px}.toolbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:14px 0}.toolbar input,.toolbar button{border:1px solid #cbd5e1;border-radius:7px;padding:8px;background:#fff}.toolbar button{cursor:pointer}.toolbar input{min-width:180px;flex:1}.toolbar .column-search{min-width:280px}.match-count{font-size:12px;color:#64748b}.table-wrap{overflow:auto;max-height:70vh;border:1px solid #e2e8f0;border-radius:8px}table{width:100%;border-collapse:collapse;font-size:12px}th{position:sticky;top:0;background:#f8fafc;z-index:1;text-align:left}th,td{padding:10px;border-bottom:1px solid #e2e8f0;vertical-align:top}code{white-space:pre-wrap;display:block;background:#f1f5f9;border-radius:6px;padding:8px;max-width:600px}.pill,.status{display:inline-block;border:1px solid #cbd5e1;border-radius:999px;padding:2px 7px;font-size:11px}.status{font-weight:600}.database_verified{color:#047857;border-color:#6ee7b7;background:#ecfdf5}.statically_resolved{color:#92400e;border-color:#fcd34d;background:#fffbeb}.unresolved{color:#b91c1c;border-color:#fca5a5;background:#fef2f2}.logic{border:1px solid #e2e8f0;border-radius:8px;padding:12px;margin:8px 0}.logic strong{margin-right:8px}.logic code{margin-top:8px}.diagnostics li{margin:9px 0}.diagnostics .error{color:#b91c1c}.diagnostics .warning{color:#92400e}.no-match,.empty-output{text-align:center;padding:20px;color:#64748b}
</style></head><body>
<header><h1>${escapeHtml(analysis.object.schema)}.${escapeHtml(analysis.object.name)}</h1><div class="meta"><span>${escapeHtml(
    analysis.object.database
  )}</span><span>${escapeHtml(analysis.object.source_mode)} definition</span><span>${escapeHtml(
    analysis.status
  )}</span><span>Hash ${escapeHtml(analysis.object.definition_hash.slice(0, 12))}</span><span>${escapeHtml(
    analysis.analyzer_version
  )}</span><span>Analyzed ${escapeHtml(analysis.analyzed_at)}</span><span>Modified ${escapeHtml(
    analysis.object.modified_at ?? "unknown"
  )}</span></div></header>
<main><div class="summary"><div class="card"><strong>${analysis.coverage.output_columns}</strong>Output columns</div><div class="card"><strong>${analysis.coverage.result_sets}</strong>Result paths</div><div class="card"><strong>${analysis.coverage.joins}</strong>Joins</div><div class="card"><strong>${analysis.coverage.unresolved_columns + analysis.coverage.unresolved_joins}</strong>Unresolved facts</div></div>
<div class="banner ${escapeHtml(analysis.status)}">${escapeHtml(analysis.safety)}</div>
${diagnostics ? `<section class="diagnostics"><h2>Diagnostics</h2><ul>${diagnostics}</ul></section>` : ""}
${allJoins ? `<section class="result-set"><h2>All joins in this procedure</h2>${allJoins}</section>` : ""}
${resultSets || '<section class="result-set">No returning result set was detected.</section>'}
</main><script>
document.querySelectorAll('.result-set').forEach(function(section){var search=section.querySelector('.column-search'),kind=section.querySelector('.kind-filter'),evidence=section.querySelector('.evidence-filter'),clear=section.querySelector('.clear-filter'),rows=Array.from(section.querySelectorAll('tbody tr')),count=section.querySelector('.match-count'),empty=section.querySelector('.no-match');if(!search)return;function apply(){var q=search.value.trim().toLowerCase(),k=kind.value.trim().toLowerCase(),e=evidence.value.trim().toLowerCase(),shown=0;rows.forEach(function(row){var visible=(!q||row.dataset.search.includes(q))&&(!k||row.dataset.kind.includes(k))&&(!e||row.dataset.evidence.includes(e));row.hidden=!visible;if(visible)shown++});count.textContent=shown+' of '+rows.length+' columns';if(empty)empty.hidden=shown!==0}function reset(){search.value='';kind.value='';evidence.value='';apply();search.focus()}search.addEventListener('input',apply);kind.addEventListener('input',apply);evidence.addEventListener('input',apply);clear.addEventListener('click',reset);search.addEventListener('keydown',function(event){if(event.key==='Escape')reset()})});document.addEventListener('keydown',function(event){var target=event.target,editing=target&&(['INPUT','TEXTAREA','SELECT'].includes(target.tagName)||target.isContentEditable);if(event.key==='/'&&!editing){event.preventDefault();var search=document.querySelector('.column-search');if(search)search.focus()}});
</script></body></html>`;
}

export function downloadSpViewerHtml(analysis: SpViewerAnalysis) {
  try {
    const html = buildSpViewerHtml(analysis);
    const blob = new Blob([html], { type: "text/html;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${analysis.object.schema}.${analysis.object.name}`.replace(/[^\w.-]+/g, "_") + "-viewer.html";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  } catch {
    // Keep the viewer usable if the browser blocks downloads.
  }
}
