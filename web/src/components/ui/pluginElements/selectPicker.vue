<template>
    <div>
        <b-form-group>
            <b-form-tags
                v-model="selected_value"
                @input="$emit('input', $event)"
                no-outer-focus style="margin-bottom: -0.75em;"
            >
                <template v-slot="{ tags, disabled, addTag, removeTag }">
                    <ul v-if="tags.length > 0" class="list-inline d-inline-block mb-2">
                        <li v-for="tag in tags" :key="tag" class="list-inline-item">
                            <b-form-tag
                            @remove="removeTag(tag)"
                            :title="tag"
                            :disabled="disabled"
                            variant="info"
                            >{{ textByValue[tag] || tag }}</b-form-tag>
                        </li>
                        <b-button
                            variant="danger"
                            size="xs"
                            class="px-2"
                            @click="clearAll(removeTag)"
                        >
                        <i class="fa fa-trash mr-1"></i>Clear All
                        </b-button>
                    </ul>

                    <b-dropdown size="sm" variant="outline-secondary" block menu-class="w-100" boundary="scrollParent" @shown="focusSearch">
                        <template #button-content>
                            <b-icon icon="tag-fill"></b-icon> Choose
                        </template>

                        <b-dropdown-form @submit.stop.prevent="() => {}">
                            <b-form-group
                                label="Search tags"
                                label-for="tag-search-input"
                                label-cols-md="auto"
                                class="mb-0"
                                label-size="sm"
                                :description="searchDesc"
                                :disabled="disabled"
                                >
                                <b-form-input
                                    v-model="search"
                                    id="tag-search-input"
                                    ref="search_input"
                                    type="search"
                                    size="sm"
                                    autocomplete="off"
                                    autofocus
                                ></b-form-input>
                            </b-form-group>
                        </b-dropdown-form>

                        <b-dropdown-item-button
                            variant="primary" size="sm" class="my-1"
                            @click="selectAll(addTag)"
                        >
                            <i class="fa fa-check-square mr-1"></i>Select All
                        </b-dropdown-item-button>

                        <b-dropdown-divider></b-dropdown-divider>

                        <div style="overflow-y: auto; max-height: 18rem;">
                            <template v-if="isGroupedOptionsPossible">
                                <div v-for="availableOptions, groupName in availableGroupedOptions" :key="groupName">
                                    <b-dropdown-group
                                        class="useCursorPointer"
                                    >
                                    <template #header>
                                        <b-dropdown-item-button @click="onGroupClick(groupName, addTag)">
                                            <b-icon icon="list-check"></b-icon> {{ groupName }}
                                        </b-dropdown-item-button>
                                    </template>

                                        <b-dropdown-item-button
                                            v-for="option in availableOptions"
                                            :key="option.value"
                                            :disabled="!isSelected(option.value)"
                                            :title="option.description || option.text"
                                            @click="onOptionClick(option.value, addTag)"
                                        >
                                            <span class="picker-option">
                                                <span class="picker-option-text">{{ option.short || option.text }}</span>
                                                <small v-if="option.hint" :class="hintClass(option)">{{ option.hint }}</small>
                                            </span>
                                        </b-dropdown-item-button>
                                    </b-dropdown-group>
                                </div>
                            </template>
                            <template v-else>
                                <b-dropdown-item-button
                                    v-for="option in availableOptions"
                                    :key="option.value"
                                    :disabled="!isSelected(option.value)"
                                    :title="option.description || option.text"
                                    @click="onOptionClick(option.value, addTag)"
                                >
                                    <span class="picker-option">
                                        <span class="picker-option-text">{{ option.short || option.text }}</span>
                                        <small v-if="option.hint" :class="hintClass(option)">{{ option.hint }}</small>
                                    </span>
                                </b-dropdown-item-button>
                            </template>
    
                            <b-dropdown-text v-if="availableOptions.length === 0">
                                There are no option available to select
                            </b-dropdown-text>
                        </div>
                    </b-dropdown>
            </template>
        </b-form-tags>
    </b-form-group>
</div>
</template>

<script>
export default {
    props: {
        options: {
            type: Array,
            required: true
        },
        value: {
            type: Array,
            required: true
        },
    },
    data() {
        return {
            search: '',
            selected_value: [],
        }
    },
    computed: {
        textByValue() {
            const indexedText = {}
            this.options.forEach(option => {
                indexedText[option.value] = option.text
            });
            return indexedText
        },
        criteria() {
            return this.search.trim().toLowerCase()
        },
        availableOptions() {
            const criteria = this.criteria
            let options = this.options.filter(opt => this.selected_value.indexOf(opt.value) === -1)
            if (criteria) {
                options = this.matchingOptions(options)
            }
            return options
        },
        availableGroupedOptions() {
            let groupedOptions = this.availableOptions
            if (this.isGroupedOptionsPossible) {
                groupedOptions = Object.groupBy(this.availableOptions, ({ group }) => group)
            }
            return groupedOptions
        },
        isGroupedOptionsPossible() {
            return this.availableOptions.length > 0 && this.availableOptions[0].group !== undefined
        },
        searchDesc() {
            if (this.criteria && this.availableOptions.length === 0) {
                return 'There are no tags matching your search criteria'
            }
            return ''
        },
    },
    methods: {
        hintClass(option) {
            return ['picker-option-hint', option.hint_variant ? `picker-option-hint-${option.hint_variant}` : '']
        },
        isSelected(value) {
            return this.selected_value.indexOf(value) === -1
        },
        matchingOptions(options) {
            if (!options) {
                options = this.options
            }
            return options.filter(opt => opt.value.toLowerCase().indexOf(this.criteria) > -1 || opt.text.toLowerCase().indexOf(this.criteria) > -1);
        },
        onOptionClick(selectedOption, addTag ) {
            addTag(selectedOption)
            this.search = ''
        },
        onGroupClick(selectedGroup, addTag ) {
            this.availableGroupedOptions[selectedGroup].forEach(option => {
                addTag(option.value)
            });
            this.search = ''
        },
        selectAll(addTag) {
            this.matchingOptions().forEach(option => {
                addTag(option.value)
            });
            this.search = ''
        },
        focusSearch() {
            if (this.$refs.search_input) {
                this.$refs.search_input.focus()
            }
        },
        clearAll(removeTag) {
            this.selected_value.forEach(value => {
                removeTag(value)
            });
        }
    },
    mounted() {
        this.selected_value = this.value
    },
}
</script>

<style scoped>
.picker-option {
    display: flex;
    align-items: baseline;
    gap: 0.75rem;
}

.picker-option-text {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.picker-option-hint {
    flex: 0 0 auto;
    color: #6c757d;
    font-variant-numeric: tabular-nums;
}

.picker-option-hint-warning {
    color: #8a5a00;
}

.picker-option-hint-success {
    color: #1e7e34;
}

.dropdown-header:hover {
    color: #16181b;
    text-decoration: none;
    background-color: #e9ecef;
}
</style>