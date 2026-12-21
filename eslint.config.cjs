const globals = require("globals");
const jsdoc = require("eslint-plugin-jsdoc");

const odooMajor = Number.parseInt(process.env.ODOO_VERSION || "19", 10) || 19;

const srcRestrictedSyntax = [
    ...(odooMajor >= 18
        ? [
              {
                  selector:
                      "CallExpression[callee.name='useService'][arguments.0.value='rpc']",
                  message:
                      "[AGENT-FIX] useService('rpc') was removed in Odoo 18+; use import {rpc} from '@web/core/network/rpc' inside static/src/services/ or static/src/primitives/.",
              },
          ]
        : []),
    ...(odooMajor >= 17
        ? [
              {
                  selector:
                      "CallExpression[callee.object.name='odoo'][callee.property.name='define']",
                  message:
                      "[AGENT-FIX] Legacy odoo.define(...) AMD module is forbidden; use native ES module import/export.",
              },
          ]
        : []),
    {
        selector: "AssignmentExpression[left.property.name='innerHTML']",
        message:
            "[AGENT-FIX] Unsafe DOM innerHTML mutation; render via OWL QWeb t-out or markup().",
    },
    {
        selector: "AssignmentExpression[left.property.name='outerHTML']",
        message:
            "[AGENT-FIX] Unsafe DOM outerHTML mutation; render via OWL QWeb t-out or markup().",
    },
    {
        selector:
            "CallExpression[callee.object.name='document'][callee.property.name='write']",
        message: "[AGENT-FIX] document.write() is forbidden in OWL/Odoo.",
    },
];

const config = [
    {
        ignores: [
            "01_base/**",
            "01_enterprise/**",
            "02_modules/apps/base_account_budget/**",
            "02_modules/apps/base_accounting_kit/**",
            ".venv/**",
            "node_modules/**",
            ".agents/**",
            ".harness/**",
            "**/static/lib/**",
            "**/static/src/lib/**",
        ],
    },
    {
        plugins: {
            jsdoc,
        },

        languageOptions: {
            globals: {
                _: "readonly",
                $: "readonly",
                fuzzy: "readonly",
                jQuery: "readonly",
                moment: "readonly",
                odoo: "readonly",
                openerp: "readonly",
                owl: "readonly",
                luxon: "readonly",
                QUnit: "readonly",
                ...globals.browser,
            },

            ecmaVersion: 2024,
            sourceType: "script",
        },

        rules: {
            "accessor-pairs": "warn",
            "array-callback-return": "warn",
            "callback-return": "warn",
            "capitalized-comments": [
                "warn",
                "always",
                {
                    ignoreConsecutiveComments: true,
                    ignoreInlineComments: true,
                },
            ],
            complexity: ["warn", 15],
            "constructor-super": "warn",
            "dot-notation": "warn",
            eqeqeq: "warn",
            "global-require": "warn",
            "handle-callback-err": "warn",
            "id-blacklist": "warn",
            "id-match": "warn",
            "init-declarations": "error",
            "max-depth": "warn",
            "max-nested-callbacks": "warn",
            "max-statements-per-line": "warn",
            "no-alert": "warn",
            "no-array-constructor": "warn",
            "no-caller": "warn",
            "no-case-declarations": "warn",
            "no-class-assign": "warn",
            "no-cond-assign": "error",
            "no-const-assign": "error",
            "no-constant-condition": "warn",
            "no-control-regex": "warn",
            "no-debugger": "error",
            "no-delete-var": "warn",
            "no-div-regex": "warn",
            "no-dupe-args": "error",
            "no-dupe-class-members": "error",
            "no-dupe-keys": "error",
            "no-duplicate-case": "error",
            "no-duplicate-imports": "error",
            "no-else-return": "warn",
            "no-empty-character-class": "warn",
            "no-empty-function": "error",
            "no-empty-pattern": "error",
            "no-empty": "warn",
            "no-eq-null": "error",
            "no-eval": "error",
            "no-ex-assign": "error",
            "no-extend-native": "warn",
            "no-extra-bind": "warn",
            "no-extra-boolean-cast": "warn",
            "no-extra-label": "warn",
            "no-fallthrough": "warn",
            "no-func-assign": "error",
            "no-global-assign": "error",
            "no-implicit-coercion": [
                "warn",
                {
                    allow: ["~"],
                },
            ],
            "no-implicit-globals": "warn",
            "no-implied-eval": "warn",
            "no-inline-comments": "warn",
            "no-inner-declarations": "warn",
            "no-invalid-regexp": "warn",
            "no-irregular-whitespace": "warn",
            "no-iterator": "warn",
            "no-label-var": "warn",
            "no-labels": "warn",
            "no-lone-blocks": "warn",
            "no-lonely-if": "error",
            "no-mixed-requires": "error",
            "no-multi-str": "warn",
            "no-native-reassign": "error",
            "no-negated-condition": "warn",
            "no-negated-in-lhs": "error",
            "no-new-func": "warn",
            "no-new-object": "warn",
            "no-new-require": "warn",
            "no-new-symbol": "warn",
            "no-new-wrappers": "warn",
            "no-new": "warn",
            "no-obj-calls": "warn",
            "no-octal-escape": "warn",
            "no-octal": "warn",
            "no-param-reassign": "warn",
            "no-path-concat": "warn",
            "no-process-env": "warn",
            "no-process-exit": "warn",
            "no-proto": "warn",
            "no-prototype-builtins": "warn",
            "no-redeclare": "warn",
            "no-regex-spaces": "warn",
            "no-restricted-globals": "warn",
            "no-restricted-imports": "warn",
            "no-restricted-modules": "warn",
            "no-restricted-syntax": "warn",
            "no-return-assign": "error",
            "no-script-url": "warn",
            "no-self-assign": "warn",
            "no-self-compare": "warn",
            "no-sequences": "warn",
            "no-shadow-restricted-names": "warn",
            "no-shadow": "warn",
            "no-sparse-arrays": "warn",
            "no-sync": "warn",
            "no-this-before-super": "warn",
            "no-throw-literal": "warn",
            "no-undef-init": "warn",
            "no-undef": "error",
            "no-unmodified-loop-condition": "warn",
            "no-unneeded-ternary": "error",
            "no-unreachable": "error",
            "no-unsafe-finally": "error",
            "no-unused-expressions": "error",
            "no-unused-labels": "error",
            "no-unused-vars": "error",
            "no-use-before-define": "error",
            "no-useless-call": "warn",
            "no-useless-computed-key": "warn",
            "no-useless-concat": "warn",
            "no-useless-constructor": "warn",
            "no-useless-escape": "warn",
            "no-useless-rename": "warn",
            "no-void": "warn",
            "no-with": "warn",
            "operator-assignment": ["error", "always"],
            "prefer-const": "warn",
            radix: "warn",
            "require-yield": "warn",
            "sort-imports": "warn",
            "spaced-comment": ["error", "always"],
            strict: ["error", "function"],
            "use-isnan": "error",

            "jsdoc/check-tag-names": ["warn", {definedTags: ["odoo-module"]}],
            "jsdoc/check-types": "warn",
            "jsdoc/require-param-description": "off",
            "jsdoc/require-return": "off",
            "jsdoc/require-return-description": "off",
            "jsdoc/require-return-type": "off",

            "valid-typeof": "warn",
            yoda: "warn",
        },

        settings: {
            jsdoc: {
                tagNamePreference: {
                    arg: "param",
                    argument: "param",
                    augments: "extends",
                    constructor: "class",
                    exception: "throws",
                    func: "function",
                    method: "function",
                    prop: "property",
                    return: "returns",
                    virtual: "abstract",
                    yield: "yields",
                },
                preferredTypes: {
                    array: "Array",
                    bool: "Boolean",
                    boolean: "Boolean",
                    number: "Number",
                    object: "Object",
                    str: "String",
                    string: "String",
                },
            },
        },
    },
    {
        files: ["**/*.esm.js", "**/static/src/**/*.js"],

        languageOptions: {
            ecmaVersion: 2024,
            sourceType: "module",
        },

        rules: {
            strict: "off",
            complexity: ["error", 10],
            "max-depth": ["error", 3],
            "max-nested-callbacks": ["error", 3],
            "max-params": ["error", 3],
            "max-statements": ["error", 35],
            "max-lines": [
                "error",
                {max: 1000, skipBlankLines: true, skipComments: true},
            ],
            "max-lines-per-function": [
                "error",
                {max: 60, skipBlankLines: true, skipComments: true, IIFEs: true},
            ],
            "max-classes-per-file": ["error", 1],
            "no-restricted-syntax": ["error", ...srcRestrictedSyntax],
        },
    },
    {
        files: ["**/static/src/domain/**/*.js"],

        rules: {
            "no-restricted-imports": [
                "error",
                {
                    paths: [
                        {
                            name: "@odoo/owl",
                            message:
                                "[AGENT-FIX] static/src/domain/ must remain pure JS without @odoo/owl; keep reactive UI in components/.",
                        },
                    ],
                    patterns: [
                        {
                            group: [
                                "@web/*",
                                "@mail/*",
                                "../services/*",
                                "../components/*",
                                "../views/*",
                            ],
                            message:
                                "[AGENT-FIX] static/src/domain/ must not import Odoo framework, services, components, or views.",
                        },
                    ],
                },
            ],
            "no-restricted-globals": [
                "error",
                {
                    name: "window",
                    message:
                        "[AGENT-FIX] Do not access window in pure domain/; pass data from components/ or services/.",
                },
                {
                    name: "document",
                    message:
                        "[AGENT-FIX] Do not access document in pure domain/; keep DOM in OWL templates.",
                },
                {
                    name: "fetch",
                    message:
                        "[AGENT-FIX] Do not call fetch() in pure domain/; move network I/O to services/ or primitives/.",
                },
                {
                    name: "XMLHttpRequest",
                    message:
                        "[AGENT-FIX] Do not use XMLHttpRequest in pure domain/; move network I/O to services/ or primitives/.",
                },
                {
                    name: "localStorage",
                    message:
                        "[AGENT-FIX] Do not access localStorage in pure domain/; inject stored values as parameters.",
                },
                {
                    name: "sessionStorage",
                    message:
                        "[AGENT-FIX] Do not access sessionStorage in pure domain/; inject stored values as parameters.",
                },
                {
                    name: "setTimeout",
                    message:
                        "[AGENT-FIX] Do not schedule timers in pure domain/; keep timing in components/ or services/.",
                },
                {
                    name: "setInterval",
                    message:
                        "[AGENT-FIX] Do not schedule timers in pure domain/; keep timing in components/ or services/.",
                },
                {
                    name: "alert",
                    message:
                        "[AGENT-FIX] Do not call alert() in pure domain/.",
                },
                {
                    name: "confirm",
                    message:
                        "[AGENT-FIX] Do not call confirm() in pure domain/.",
                },
            ],
            "no-restricted-syntax": [
                "error",
                {
                    selector:
                        "CallExpression[callee.object.name='Date'][callee.property.name='now']",
                    message:
                        "[AGENT-FIX] Pass timestamp as a parameter into pure domain/ instead of calling Date.now().",
                },
                {
                    selector: "NewExpression[callee.name='Date'][arguments.length=0]",
                    message:
                        "[AGENT-FIX] Pass reference Date as a parameter into pure domain/ instead of calling new Date().",
                },
                {
                    selector:
                        "CallExpression[callee.object.name='Math'][callee.property.name='random']",
                    message:
                        "[AGENT-FIX] Pure domain/ logic must be deterministic; pass randomness or seed as an argument.",
                },
                {
                    selector: "CallExpression[callee.name='rpc']",
                    message:
                        "[AGENT-FIX] Do not call rpc() inside pure domain/; move RPC calls to services/ or primitives/.",
                },
            ],
        },
    },
    {
        files: [
            "**/static/src/components/**/*.js",
            "**/static/src/views/**/*.js",
        ],

        rules: {
            "no-restricted-globals": [
                "error",
                {
                    name: "fetch",
                    message:
                        "[AGENT-FIX] Keep OWL components/views thin; move fetch() into static/src/services/ or static/src/primitives/.",
                },
                {
                    name: "XMLHttpRequest",
                    message:
                        "[AGENT-FIX] Keep OWL components/views thin; move XMLHttpRequest into static/src/services/ or static/src/primitives/.",
                },
                {
                    name: "localStorage",
                    message:
                        "[AGENT-FIX] Move storage I/O out of OWL components/views into static/src/services/.",
                },
                {
                    name: "sessionStorage",
                    message:
                        "[AGENT-FIX] Move storage I/O out of OWL components/views into static/src/services/.",
                },
            ],
            "no-restricted-syntax": [
                "error",
                ...(odooMajor >= 18
                    ? [
                          {
                              selector:
                                  "CallExpression[callee.name='useService'][arguments.0.value='rpc']",
                              message:
                                  "[AGENT-FIX] useService('rpc') was removed in Odoo 18+; use import {rpc} from '@web/core/network/rpc' inside static/src/services/ or static/src/primitives/.",
                          },
                      ]
                    : []),
                {
                    selector:
                        "AssignmentExpression[left.property.name='innerHTML']",
                    message:
                        "[AGENT-FIX] Unsafe DOM innerHTML mutation; render via OWL QWeb t-out or markup().",
                },
                {
                    selector:
                        "AssignmentExpression[left.property.name='outerHTML']",
                    message:
                        "[AGENT-FIX] Unsafe DOM outerHTML mutation; render via OWL QWeb t-out or markup().",
                },
                {
                    selector:
                        "CallExpression[callee.object.name='document'][callee.property.name='write']",
                    message:
                        "[AGENT-FIX] document.write() is forbidden in OWL/Odoo.",
                },
                {
                    selector:
                        "AssignmentExpression[left.object.object.type='ThisExpression'][left.object.property.name='props']",
                    message:
                        "[AGENT-FIX] Mutating this.props directly breaks OWL reactivity; copy to useState() or emit a callback prop.",
                },
            ],
        },
    },
    {
        files: [
            "**/static/tests/**/*.js",
            "**/*.test.js",
            "**/*.spec.js",
        ],

        languageOptions: {
            ecmaVersion: 2024,
            sourceType: "module",
            globals: {
                describe: "readonly",
                test: "readonly",
                expect: "readonly",
                before: "readonly",
                beforeEach: "readonly",
                after: "readonly",
                afterEach: "readonly",
                QUnit: "readonly",
            },
        },

        rules: {
            strict: "off",
            "max-lines": "off",
            "max-lines-per-function": "off",
            "max-statements": "off",
            "max-nested-callbacks": "off",
            "max-params": "off",
            "max-classes-per-file": "off",
            "no-restricted-globals": "off",
            "no-restricted-syntax":
                odooMajor >= 18
                    ? [
                          "error",
                          {
                              selector:
                                  "CallExpression[callee.object.name='QUnit'][callee.property.name=/^(module|test)$/]",
                              message:
                                  "[AGENT-FIX] QUnit is removed in Odoo 18+; use @odoo/hoot (describe, test, expect).",
                          },
                      ]
                    : "off",
            "no-restricted-imports": "off",
        },
    },
];

module.exports = config;
