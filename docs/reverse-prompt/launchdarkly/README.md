# Melodyfire RPE | LaunchDarkly completion
**Status: verified offline package, not applied remotely.** This is a separate, tool-free Completion-mode AI Config for the reverse-prompt engineer. It is not a tool-calling agent, not the proposed general-purpose `composer-2`, and not the image generation or visual analysis runtime.

## File map
- `completion-system.txt`: paste into one system message, in Completion mode. The app supplies evidence as user input; do not add a competing user-message template or interpolate image data.
- `create-config.json`: REST create body. No default variation attached.
- `create-variation.template.json`: variation template. Replace both model placeholders with the verified OpenAI model config key and **integer** version; don't guess model availability. Choose a low-variance setting only if the selected model supports it and limit output to a modest token budget.
- `completion-output.schema.json`: local strict response contract (not canonical Image Semantics IR, not an automatically uploaded skill). The provider is asked for plain JSON, then the app rejects mismatches instead of trusting provider behavior. If adding provider-side structured output, verify the model/handler's supported schema subset first, and retain all the local limits.
- `fixtures/`: synthetic evidence examples and candidate output shapes. These are not actual model runs, uploads, or evaluation evidence.
- `validate_bundle.py`: offline checks; from this folder run `python -B validate_bundle.py` with `jsonschema` installed.

## Bounded account setup
1. Sign into the correct workspace. Verify the **project and non-production environment keys**. Use a disposable project without live consumers when available. A dashboard created with an initial default variation can automatically target it in all environments; avoid that flow in a shared production project.
2. Read the target config and targeting state before writing. If `melodyfire-rpe-completions` already exists or the environment identity is unclear, stop; reconcile rather than create or replace it. Never modify `composer-2`.
3. In a verified sandbox, create the bare config with `POST /api/v2/projects/{projectKey}/ai-configs`. Create the filled variation separately with `POST /api/v2/projects/{projectKey}/ai-configs/melodyfire-rpe-completions/variations`. Use a management credential scoped to the expected project and actions, never the SDK key. Do not publish or change non-sandbox targeting.
4. Read back the mode, variation name and version, model config key/version, system text, tool list, and environment targeting. Turn on only the explicit test service context in a verified sandbox; if unexpected targeting appears, stop and roll back in the test environment. Do not widen rollout to production.
5. Provision the environment-specific `LD_SDK_KEY` and provider credential through server secrets. Keep management credentials out of the app. The server's completion path must fail closed for unavailable/disabled config, malformed responses, and requests without consent. Local deterministic analysis remains available. Leave prompts, upload paths, hashes, images, raw sensitive text and user identifiers out of LaunchDarkly contexts and telemetry; only send bounded, consented visual evidence as provider user input.
6. Run the two synthetic cases twice with the approved staging model. Verify a denied/off case makes no provider call, rejected outputs cannot overwrite local saved artifacts, and the successful result contains one usable prompt and only candidate notes. Record config/variation/model versions, environment ID, elapsed time, and pass/fail without including secrets or private inputs. Disable the disposable variation's targeting at the end.

## Files versus skills
LaunchDarkly agent skills are versioned Markdown instructions for compatible agent variations. They're not a generic private file repository or a requirement for this Completion-mode config. Keep manifests, schemas and fixtures code-side, versioned and hash pinned where appropriate. The completion output is a draft; canonical IR stays local, and optional future judges remain advisory. Don't enable traces that include uploaded data or seed a live evaluation with private images.

## Official references
- [Create AI Config](https://launchdarkly.com/docs/eu-docs/api/agent-control/post-ai-config)
- [Create a variation](https://launchdarkly.com/docs/api/agent-control/post-ai-config-variation?explorer=true)
- [AgentControl quickstart](https://launchdarkly.com/docs/home/agentcontrol/quickstart)
- [Python AI SDK](https://launchdarkly.com/docs/sdk/ai/python)
- [Agent skills](https://launchdarkly.com/docs/home/agentcontrol/agent-skills)
