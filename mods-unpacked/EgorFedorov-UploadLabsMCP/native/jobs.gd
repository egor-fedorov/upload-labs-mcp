extends RefCounted
## Calls run on detached data. Completion resumes callers on the main thread.

class Job:
	signal done(value: Variant)
	var task: int
	var work: Callable
	var value: Variant

	func execute() -> void:
		value = work.call()

var active: Array[Job] = []
var stopped := false

func run(work: Callable) -> Variant:
	if stopped or active.size() >= 12:
		return null
	var job := Job.new()
	job.work = work
	job.task = WorkerThreadPool.add_task(job.execute)
	active.append(job)
	return await job.done

func pump() -> void:
	for job in active.duplicate():
		if WorkerThreadPool.is_task_completed(job.task):
			WorkerThreadPool.wait_for_task_completion(job.task)
			active.erase(job)
			job.done.emit(job.value)

func close() -> void:
	stopped = true
	for job in active.duplicate():
		WorkerThreadPool.wait_for_task_completion(job.task)
		active.erase(job)
		job.done.emit(null)
