"""Explicit CSV report export only. No source/destination file operations."""
import csv
import io
import os
from core.organization import check_cancel
from core.organization_paths import key


def spreadsheet_cell(value):
    text=str(value)
    stripped=text
    while stripped and (stripped[0].isspace() or stripped[0]=='\ufeff'):
        stripped=stripped[1:]
    if stripped.startswith(('=','+','-','@')) or any(ord(c)<32 for c in text[:1]):
        return "'"+text
    return text


def export_plan_csv(plan, output_path, *, cancel_event=None):
    """Caller must obtain an explicit export path. Never overwrite an existing file."""
    check_cancel(cancel_event)
    target=key(os.fspath(output_path))
    if target in {key(path) for entry in plan.entries for path in (entry.source,entry.destination)}:
        raise ValueError('A report cannot use a source or proposed destination path.')
    buffer=io.StringIO(newline='')
    writer=csv.writer(buffer,quoting=csv.QUOTE_ALL)
    writer.writerow(('SpaceWise virtual organization plan — no files moved',))
    for label,value in (('Plan',plan.name),('Plan ID',plan.plan_id),('Created',plan.created_at),('Updated',plan.updated_at),
                        ('Scan identity',plan.source.scan_identity),('Scan location',plan.source.scan_location),
                        ('Scan completed',plan.source.scan_completed_at),('Validation','Point-in-time metadata preview; not execution authorization')):
        writer.writerow((label,spreadsheet_cell(value)))
    writer.writerow(('Current path','Proposed path','Category','Logical bytes','Status','Selected','Reason','Warnings','Related duplicate paths'))
    for index,entry in enumerate(plan.entries):
        if index%256==0:check_cancel(cancel_event)
        warnings=entry.warnings or (('Metadata not checked.',) if entry.validation!='checked' else ())
        writer.writerow(tuple(spreadsheet_cell(value) for value in (entry.source,entry.destination,entry.category,entry.size,
            entry.status,'Yes' if entry.selected else 'No',entry.reason,'; '.join(warnings),' | '.join(entry.duplicate_paths))))
    check_cancel(cancel_event)
    # Final bounded report write is not interruptible; no user file is overwritten.
    # If an I/O error leaves a partial new report, the caller reports failure.
    with open(output_path,'x',encoding='utf-8-sig',newline='') as stream:
        stream.write(buffer.getvalue())
    return os.fspath(output_path)
