import type { UsageLogResponse } from "@/api/types";
import { Table, TableBody, TableHead, Td, Th } from "@/components/ui/Table";
import { formatActivity, formatDateTime, formatDuration, formatNumber } from "@/lib/format";

/** `compact` leaves out the technical columns. */
export function UsageTable({ logs, compact = false }: { logs: UsageLogResponse[]; compact?: boolean }) {
  return (
    <Table>
      <TableHead>
        <tr>
          <Th>Activity</Th>
          <Th>Text</Th>
          {!compact && (
            <>
              <Th className="text-right">Passages</Th>
              <Th className="text-right">Tokens</Th>
              <Th className="text-right">Time taken</Th>
            </>
          )}
          <Th className="text-right">Credits</Th>
          <Th className="hidden text-right sm:table-cell">When</Th>
        </tr>
      </TableHead>
      <TableBody>
        {logs.map((log) => (
          <tr key={log.id} className="transition-colors hover:bg-canvas">
            <Td title={log.endpoint}>{formatActivity(log.endpoint)}</Td>
            <Td className="w-full max-w-0 min-w-40">
              <span className="block truncate text-ink" title={log.query_text}>
                {log.query_text}
              </span>
            </Td>
            {!compact && (
              <>
                <Td className="text-right tabular-nums">{log.chunks_retrieved}</Td>
                <Td className="text-right tabular-nums">{formatNumber(log.total_tokens)}</Td>
                <Td className="text-right whitespace-nowrap tabular-nums">{formatDuration(log.latency_ms)}</Td>
              </>
            )}
            <Td className="text-right tabular-nums">{formatNumber(log.credits_charged)}</Td>
            <Td className="hidden text-right whitespace-nowrap sm:table-cell">{formatDateTime(log.created_at)}</Td>
          </tr>
        ))}
      </TableBody>
    </Table>
  );
}
