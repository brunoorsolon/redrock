def dependents(needs):
    tasks = {}
    for task, others in needs.items():
        for name in (task, *others):
            tasks.setdefault(name, len(tasks))
    # Depth first without recursion; a task is put after everything it needs.
    order, state = [], {}
    for first in tasks:
        stack = [(first, None)]
        while stack:
            task, rest = stack.pop()
            if rest is None:
                if state.get(task) == 2:
                    continue
                if state.get(task) == 1:
                    raise ValueError("the tasks need each other in a circle")
                state[task], rest = 1, iter(needs.get(task, ()))
            for other in rest:
                if state.get(other) != 2:
                    stack += [(task, rest), (other, None)]
                    break
            else:
                state[task] = 2
                order.append(task)
    waiting = dict.fromkeys(tasks, 0)
    for task in reversed(order):
        mine = waiting[task] | 1 << tasks[task]
        for other in needs.get(task, ()):
            waiting[other] |= mine
    return {task: waiting[task].bit_count() for task in tasks}
