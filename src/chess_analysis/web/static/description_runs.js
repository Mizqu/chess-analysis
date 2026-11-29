// Catalog descriptions as Claude writes them: one run at a time, which describes one
// variant or several, one after another.

import {readAnswer} from "./claude_answer.js"
import {element} from "./rendering.js"

// `onChange()` is called when `current` or `failure` changes. `onAnswered(openingId)`
// is called after every answer, also a broken one, and resolves once the page shows
// what was saved.
export function createDescriptionRuns({onChange, onAnswered}) {
    // `{openingId, variantIds, variantId, done, controller, output}` of the running
    // run: the variant being described, how many are done and the text of its answer.
    let run = null
    // Opening and variant -> why the latest request to describe it failed.
    const failures = new Map()
    // How the latest run over several variants ended, or null.
    let ended = null

    const keyOf = (openingId, variantId) => JSON.stringify([openingId, variantId])

    async function describe(openingId, variantId, regenerate) {
        const {controller, output} = run
        const url = `/api/catalog/${encodeURIComponent(openingId)}`
            + `/variants/${encodeURIComponent(variantId)}/description`
        try {
            await readAnswer(url, {
                body: {regenerate},
                signal: controller.signal,
                onText: (piece) => output.append(piece),
            })
        } catch (error) {
            if (!controller.signal.aborted) {
                failures.set(keyOf(openingId, variantId), error.message)
            }
            return false
        }
        return true
    }

    return {
        // Describes the variants in order; the first failure ends the run. With
        // `regenerate` a saved description is replaced: ask the user before that for
        // one that they changed or approved. Does nothing while a run runs.
        async start(openingId, variantIds, {regenerate = false} = {}) {
            if (run !== null || variantIds.length === 0) {
                return
            }
            const controller = new AbortController()
            run = {openingId, variantIds, variantId: null, done: 0, controller, output: null}
            ended = null
            for (const variantId of variantIds) {
                failures.delete(keyOf(openingId, variantId))
                run.variantId = variantId
                run.output = element("p", "claude-text")
                onChange()
                const complete = await describe(openingId, variantId, regenerate)
                await onAnswered(openingId)
                if (complete) {
                    run.done += 1
                }
                if (!complete || controller.signal.aborted) {
                    break
                }
            }
            const {done} = run
            if (variantIds.length > 1) {
                let outcome = "Opisano warianty"
                if (controller.signal.aborted) {
                    outcome = "Przerwano opisywanie"
                } else if (done < variantIds.length) {
                    outcome = "Opisywanie zatrzymane po błędzie"
                }
                ended = {openingId, text: `${outcome}: ${done} z ${variantIds.length}.`}
            }
            run = null
            onChange()
        },

        // Stops Claude and the rest of the run.
        stop() {
            run?.controller.abort()
        },

        current: () => run,

        ended: () => ended,

        // Why the latest request to describe the variant failed, or null.
        failure: (openingId, variantId) => failures.get(keyOf(openingId, variantId)) ?? null,
    }
}
