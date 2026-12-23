"""Questions about the graph of tasks."""


def dependents(needs):
    """How many other tasks have to wait for each task, directly or through others.

    needs: {task: the tasks it needs}. A task that is only named as needed counts as a task too.
    The result has the tasks in the order in which they first appear, reading each entry from left to right."""
    tasks = []
    for task, others in needs.items():
        for name in (task, *others):
            if name not in tasks:
                tasks.append(name)

    def waits(task, wanted, path):
        if task in path:
            raise ValueError("the tasks need each other in a circle")
        return any(other == wanted or waits(other, wanted, path + [task]) for other in needs.get(task, ()))
    for task in tasks:
        waits(task, object(), [])
    return {task: sum(waits(other, task, []) for other in tasks) for task in tasks}
