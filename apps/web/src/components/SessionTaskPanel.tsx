import type { LiveTask } from "../types";
import {
  sortTasks,
  taskStatusClass,
  taskStatusLabel,
} from "../taskFormat";

export function SessionTaskPanel({
  tasks,
  onStop,
}: {
  tasks: Record<string, LiveTask>;
  onStop?: (taskId: string) => void;
}) {
  const list = sortTasks(tasks);
  if (list.length === 0) return null;
  const isActive = (task: LiveTask) =>
    task.status === "running" ||
    task.status === "in_progress" ||
    task.status === "pending";
  const running = list.filter(isActive).length;
  return (
    <details className="session-tasks" open>
      <summary>
        <span>后台任务</span>
        <span className="session-tasks-count">
          {running > 0 ? `${running} 个运行中` : `${list.length} 个`}
        </span>
      </summary>
      <div className="session-tasks-list">
        {list.map((task) => (
          <div
            className={`session-task ${taskStatusClass(task.status)}`}
            key={task.id}
          >
            <span className="session-task-dot" aria-hidden="true" />
            <span className="session-task-label" title={task.description || task.id}>
              {task.description || task.id}
            </span>
            <span className="session-task-status">
              {taskStatusLabel(task.status)}
            </span>
            {task.lastToolName && (
              <span className="session-task-tool" title={task.lastToolName}>
                {task.lastToolName}
              </span>
            )}
            {task.summary && (
              <small className="session-task-summary" title={task.summary}>
                {task.summary}
              </small>
            )}
            {onStop && isActive(task) && (
              <button
                type="button"
                className="session-task-stop"
                title="只停止这个后台任务，当前轮次继续"
                onClick={() => onStop(task.id)}
              >
                停止
              </button>
            )}
          </div>
        ))}
      </div>
    </details>
  );
}
